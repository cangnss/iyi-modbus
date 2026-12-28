// github.com/simonvetter/modbus in the comparison; see run.py.
package main

import (
	"fmt"
	"io"
	"log"
	"os"
	"slices"
	"strconv"
	"sync"
	"time"

	"github.com/simonvetter/modbus"
)

var right = []uint16{0, 7, 14, 21, 28, 35, 42, 49, 56, 63}

type device struct{ registers [1000]uint16 }

func (d *device) HandleCoils(*modbus.CoilsRequest) ([]bool, error) {
	return nil, modbus.ErrIllegalFunction
}
func (d *device) HandleDiscreteInputs(*modbus.DiscreteInputsRequest) ([]bool, error) {
	return nil, modbus.ErrIllegalFunction
}
func (d *device) HandleInputRegisters(*modbus.InputRegistersRequest) ([]uint16, error) {
	return nil, modbus.ErrIllegalFunction
}
func (d *device) HandleHoldingRegisters(r *modbus.HoldingRegistersRequest) ([]uint16, error) {
	if int(r.Addr)+int(r.Quantity) > len(d.registers) {
		return nil, modbus.ErrIllegalDataAddress
	}
	return d.registers[r.Addr : r.Addr+r.Quantity], nil
}

func check(err error) {
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}

func main() {
	quiet := log.New(io.Discard, "", 0)
	if os.Args[1] == "serve" {
		d := &device{}
		copy(d.registers[:], right)
		s, err := modbus.NewServer(&modbus.ServerConfiguration{URL: "tcp://127.0.0.1:" + os.Args[2], Timeout: time.Hour, MaxClients: 2000, Logger: quiet}, d)
		check(err)
		check(s.Start())
		select {}
	}
	var n [4]int
	for i := range n {
		n[i], _ = strconv.Atoi(os.Args[1+i])
	}
	count, every := n[1], time.Duration(n[3])*time.Millisecond
	clients := make([]*modbus.ModbusClient, count)
	for i := range clients {
		c, err := modbus.NewClient(&modbus.ClientConfiguration{URL: "tcp://127.0.0.1:" + os.Args[1], Timeout: 10 * time.Second, Logger: quiet})
		check(err)
		check(c.Open())
		_, err = c.ReadRegisters(0, 10, modbus.HOLDING_REGISTER)
		check(err)
		clients[i] = c
	}
	const places = 1000000
	times, total, wrong := make([]int32, places+1), 0, 0
	var lock sync.Mutex
	var all sync.WaitGroup
	start := time.Now()
	finish := start.Add(time.Duration(n[2]) * time.Second)
	for i, c := range clients {
		all.Add(1)
		go func() {
			defer all.Done()
			due := start.Add(every * time.Duration(i) / time.Duration(count))
			for time.Now().Before(finish) {
				if every > 0 {
					time.Sleep(time.Until(due))
					due = due.Add(every)
				}
				before := time.Now()
				got, err := c.ReadRegisters(0, 10, modbus.HOLDING_REGISTER)
				place := min(int(time.Since(before).Microseconds()), places)
				lock.Lock()
				if err != nil || !slices.Equal(got, right) {
					wrong++
				}
				times[place]++
				total++
				lock.Unlock()
			}
			c.Close()
		}()
	}
	all.Wait()
	took := time.Since(start).Seconds()
	within := func(part float64) float64 {
		left := int(float64(total) * part)
		for place, count := range times {
			if left -= int(count); left <= 0 {
				return float64(place) / 1000
			}
		}
		return 1000
	}
	fmt.Printf("%d %d %.1f %.3f %.3f\n", total, wrong, took, within(0.5), within(0.99))
}
