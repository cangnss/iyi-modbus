/* The other side of every measurement: a Modbus TCP server and a load
 * generator that use nobody's Modbus library, so that neither favours one.
 *
 *     peer serve PORT
 *     peer load PORT CONNECTIONS SECONDS EVERY_MS
 *
 * Every request reads ten holding registers from 0, and register n holds 7n. */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/tcp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/socket.h>
#include <sys/timerfd.h>
#include <time.h>
#include <unistd.h>

enum { REQUEST = 12, ANSWER = 29, PLACES = 1000000 };
struct peer { int fd, filled; double sent, due; uint16_t id; unsigned char in[64]; };

static double now(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}
static void die(const char *what) { perror(what); exit(1); }
static struct sockaddr_in local(int port) {
  struct sockaddr_in a = {.sin_family = AF_INET, .sin_port = htons(port), .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
  return a;
}
static void no_delay(int fd) { int on = 1; setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &on, sizeof on); }
static void answer(const unsigned char *q, unsigned char *a) {
  memset(a, 0, ANSWER);
  a[0] = q[0], a[1] = q[1], a[5] = 23, a[6] = q[6], a[7] = 3, a[8] = 20;
  for (int i = 0; i < 10; i++) a[10 + 2 * i] = 7 * i;
}

static void serve(int port) {
  int on = 1, listener = socket(AF_INET, SOCK_STREAM, 0), poll = epoll_create1(0);
  struct sockaddr_in a = local(port);
  setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &on, sizeof on);
  if (bind(listener, (void *)&a, sizeof a) || listen(listener, 1024)) die("listen");
  struct epoll_event e = {.events = EPOLLIN, .data.ptr = NULL}, got[256];
  epoll_ctl(poll, EPOLL_CTL_ADD, listener, &e);
  for (;;) {
    int n = epoll_wait(poll, got, 256, -1);
    for (int i = 0; i < n; i++) {
      struct peer *p = got[i].data.ptr;
      if (!p) {
        p = calloc(1, sizeof *p);
        p->fd = accept(listener, NULL, NULL);
        no_delay(p->fd);
        e.data.ptr = p;
        epoll_ctl(poll, EPOLL_CTL_ADD, p->fd, &e);
        continue;
      }
      ssize_t size = read(p->fd, p->in + p->filled, REQUEST - p->filled);
      if (size <= 0) { close(p->fd); free(p); continue; }
      if ((p->filled += size) < REQUEST) continue;
      p->filled = 0;
      unsigned char out[ANSWER];
      answer(p->in, out);
      if (write(p->fd, out, ANSWER) != ANSWER) die("write");
    }
  }
}

static void ask(struct peer *p) {
  unsigned char q[REQUEST] = {0, 0, 0, 0, 0, 6, 1, 3, 0, 0, 0, 10};
  p->id++;
  q[0] = p->id >> 8, q[1] = p->id & 255;
  p->filled = 0;
  p->sent = now();
  if (write(p->fd, q, REQUEST) != REQUEST) die("write");
}

static void load(int port, int count, double seconds, double every) {
  static uint32_t times[PLACES + 1];
  int poll = epoll_create1(0);
  struct peer *all = calloc(count, sizeof *all);
  struct sockaddr_in a = local(port);
  struct epoll_event e = {.events = EPOLLIN}, got[256];
  for (int i = 0; i < count; i++) {
    struct peer *p = all + i;
    p->fd = socket(AF_INET, SOCK_STREAM, 0);
    if (connect(p->fd, (void *)&a, sizeof a)) die("connect");
    no_delay(p->fd);
    e.data.ptr = p;
    epoll_ctl(poll, EPOLL_CTL_ADD, p->fd, &e);
  }
  long total = 0, wrong = 0;
  double start = now(), end = start + seconds * 1e3;
  for (int i = 0; i < count; i++) {
    all[i].due = every > 0 ? start + every * i / count : 0;
    if (every == 0) ask(all + i);
  }
  while (now() < end) {
    int n = epoll_wait(poll, got, 256, every > 0 ? 1 : 100);
    for (int i = 0; i < n; i++) {
      struct peer *p = got[i].data.ptr;
      ssize_t size = read(p->fd, p->in + p->filled, sizeof p->in - p->filled);
      if (size <= 0) { fprintf(stderr, "the server hung up\n"); exit(1); }
      if ((p->filled += size) < ANSWER) continue;
      double spent = now() - p->sent;
      unsigned char q[REQUEST] = {p->id >> 8, p->id & 255, 0, 0, 0, 6, 1}, right[ANSWER];
      answer(q, right);
      wrong += p->filled != ANSWER || memcmp(right, p->in, ANSWER) != 0;
      total++;
      int place = spent * 1000;
      times[place < PLACES ? place : PLACES]++;
      if (every == 0) ask(p);
    }
    if (every > 0)
      for (int i = 0; i < count; i++)
        if (now() >= all[i].due) all[i].due += every, ask(all + i);
  }
  double took = (now() - start) / 1e3, at[2] = {0.5, 0.99}, found[2];
  for (int k = 0; k < 2; k++) {
    long left = total * at[k];
    int place = 0;
    while (place < PLACES && (left -= times[place]) > 0) place++;
    found[k] = place / 1e3;
  }
  printf("%ld %ld %.1f %.3f %.3f\n", total, wrong, took, found[0], found[1]);
}

int main(int argc, char **argv) {
  if (argc == 3 && !strcmp(argv[1], "serve")) serve(atoi(argv[2]));
  if (argc == 6 && !strcmp(argv[1], "load")) return load(atoi(argv[2]), atoi(argv[3]), atof(argv[4]), atof(argv[5])), 0;
  fprintf(stderr, "usage: peer serve PORT | peer load PORT CONNECTIONS SECONDS EVERY_MS\n");
  return 2;
}
