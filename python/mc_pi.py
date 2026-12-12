#!/usr/bin/env python3
"""Monte Carlo estimate of Pi with MPI - used by the cluster performance test.

Each process throws random points at a unit square and counts how many land
inside the quarter circle; the counts are added together on rank 0.
Pi is about 4 x (points inside / all points).

Run under Slurm, e.g.:  srun -N2 -n8 python3 mc_pi.py 20000000
The argument is the number of samples per process.
This file is run directly by the nodes, so it imports nothing from the setup project.
"""
import sys
import socket
import numpy as np
from mpi4py import MPI

CHUNK = 1_000_000 # Points generated at a time (about 16 MB per process, safe on 1 GB nodes)

comm = MPI.COMM_WORLD
rank = comm.Get_rank()
size = comm.Get_size()
samples = int(sys.argv[1]) if len(sys.argv) > 1 else 20_000_000

# Independent random streams for each process (same results for the same number of processes)
rng = np.random.default_rng(np.random.SeedSequence(2026).spawn(size)[rank])

comm.Barrier()
start = MPI.Wtime()
inside = 0
left = samples
while left > 0:
	k = min(CHUNK, left)
	x = rng.random(k)
	y = rng.random(k)
	inside += int(np.count_nonzero(x * x + y * y <= 1.0))
	left -= k
total_inside = comm.reduce(inside, op=MPI.SUM, root=0)
comm.Barrier()
seconds = MPI.Wtime() - start
hosts = comm.gather(socket.gethostname(), root=0)

if rank == 0:
	total = samples * size
	pi = 4.0 * total_inside / total
	print(f"RESULT pi={pi:.8f} error={abs(pi - np.pi):.2e} samples={total} seconds={seconds:.3f} "
		f"rate={total / seconds / 1e6:.2f} procs={size} nodes={len(set(hosts))}")
