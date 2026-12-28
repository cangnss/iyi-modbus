/* libmodbus in the comparison; see run.py. It waits in the calling thread,
 * so several connections take a thread each; its server is the select loop
 * its own documentation shows. */
#include <errno.h>
#include <modbus.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/select.h>
#include <time.h>
#include <unistd.h>

enum { PLACES = 1000000 };
static int times[PLACES + 1], count, every, port;
static long total, wrong;
static double start, finish;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static modbus_t *clients[2000];

static double now(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return t.tv_sec * 1e3 + t.tv_nsec / 1e6;
}
static void check(int bad, const char *what) {
  if (bad) { fprintf(stderr, "%s: %s\n", what, modbus_strerror(errno)); exit(1); }
}

static void *run(void *arg) {
  long i = (long)arg;
  uint16_t got[10];
  double due = start + (double)every * i / count;
  while (now() < finish) {
    if (every) {
      double left = due - now();
      if (left > 0) usleep(left * 1000);
      due += every;
    }
    double before = now();
    int bad = modbus_read_registers(clients[i], 0, 10, got) != 10;
    int place = (now() - before) * 1000;
    for (int k = 0; k < 10; k++) bad |= got[k] != 7 * k;
    pthread_mutex_lock(&lock);
    times[place < PLACES ? place : PLACES]++, total++, wrong += bad;
    pthread_mutex_unlock(&lock);
  }
  return NULL;
}
static double within(double part) {
  long left = total * part;
  for (int i = 0; i <= PLACES; i++) if ((left -= times[i]) <= 0) return i / 1e3;
  return 1e3;
}

static void serve(void) {
  modbus_t *m = modbus_new_tcp("127.0.0.1", port);
  modbus_mapping_t *map = modbus_mapping_new(0, 0, 1000, 0);
  for (int i = 0; i < 10; i++) map->tab_registers[i] = 7 * i;
  int listener = modbus_tcp_listen(m, 1024), top = listener;
  check(listener < 0, "listen");
  fd_set all, ready;
  FD_ZERO(&all);
  FD_SET(listener, &all);
  for (;;) {
    ready = all;
    check(select(top + 1, &ready, NULL, NULL, NULL) < 0, "select");
    for (int fd = 0; fd <= top; fd++) {
      if (!FD_ISSET(fd, &ready)) continue;
      if (fd == listener) {
        int made = modbus_tcp_accept(m, &listener);
        FD_SET(made, &all);
        if (made > top) top = made;
        continue;
      }
      uint8_t query[MODBUS_TCP_MAX_ADU_LENGTH];
      modbus_set_socket(m, fd);
      int size = modbus_receive(m, query);
      if (size > 0) modbus_reply(m, query, size, map);
      else if (size < 0) close(fd), FD_CLR(fd, &all);
    }
  }
}

int main(int argc, char **argv) {
  if (!strcmp(argv[1], "serve")) port = atoi(argv[2]), serve();
  port = atoi(argv[1]), count = atoi(argv[2]), every = atoi(argv[4]);
  static pthread_t threads[2000];
  uint16_t got[10];
  for (int i = 0; i < count; i++) {
    clients[i] = modbus_new_tcp("127.0.0.1", port);
    modbus_set_slave(clients[i], 1);
    modbus_set_response_timeout(clients[i], 10, 0);
    check(modbus_connect(clients[i]), "connect");
    check(modbus_read_registers(clients[i], 0, 10, got) != 10, "read");
  }
  start = now(), finish = start + atoi(argv[3]) * 1e3;
  for (long i = 0; i < count; i++) pthread_create(threads + i, NULL, run, (void *)i);
  for (int i = 0; i < count; i++) pthread_join(threads[i], NULL);
  printf("%ld %ld %.1f %.3f %.3f\n", total, wrong, (now() - start) / 1e3, within(0.5), within(0.99));
  return 0;
}
