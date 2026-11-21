import os, sys
import re
import time
import copy
import random
import numpy as np

iters = 180
begin2end = 1




import argparse
_ap = argparse.ArgumentParser(description="RIO baseline for GCC flag autotuning (paper protocol)")
_ap.add_argument('--src_dir', required=True, help='benchmark directory (compile/run cwd)')
_ap.add_argument('--flags_file', required=True, help='162flags.txt (flag pool, file order)')
_ap.add_argument('--compile_tmpl', default="{gcc} {opt} {flags} *.c -o a.out -lm")
_ap.add_argument('--run_cmd', default="./__run 1")
_ap.add_argument('--clean_cmd', default="rm -rf *.o *.I *.s a.out")
_ap.add_argument('--baseline_cmd', default='', help='-O3 reference build (default: compile_tmpl with -O3 and no flags)')
_ap.add_argument('--flag_mode', choices=['gcc', 'llvm'], default='gcc')
_ap.add_argument('--check_cmd', default='', help='output check after each tuned run (exit 0 = valid)')
_ap.add_argument('--time_budget', type=int, default=6000)
_ap.add_argument('--n_measure', type=int, default=5, help='measurements per configuration (median)')
_ap.add_argument('--log_file', required=True)
_args = _ap.parse_args()
random.seed(123)
np.random.seed(123)

path = _args.src_dir
LOG_DIR = os.path.abspath(_args.log_file)
os.makedirs(os.path.dirname(LOG_DIR), exist_ok=True)
os.chdir(path)
TIME_BUDGET = _args.time_budget + 100   # slack for the last checkpoint
N_MEASURE = _args.n_measure
cmd3 = _args.baseline_cmd or _args.compile_tmpl.format(gcc='gcc', opt='-O3', flags='')
FLAG_MODE = _args.flag_mode
CHECK_CMD = _args.check_cmd
cmd4 = _args.clean_cmd
cmd5 = _args.run_cmd
def _compile_with(flags):
    return _args.compile_tmpl.format(gcc='gcc', opt='-O2', flags=flags)
with open(_args.flags_file) as _f:
    # gcc: '-f...' split on commas or spaces, llvm: one pass per line or comma
    _toks = [t.strip() for t in re.split(r"[,\n]+", _f.read()) if t.strip()]
    options = []
    for _t in _toks:
        options.extend(_x for _x in (_t.split() if _t.startswith('-') else [_t]) if _x)

def write_log(ss, file):
    with open(file, 'a') as log:
        log.write(ss + '\n')
def generate_opts(independent):
    result = []
    for k, s in enumerate(independent):
        if s == 1:
            result.append(options[k])
    independent = result

    return independent


def get_objective_score(independent):
    independent = generate_opts(independent)
    failed_configurations = []

    def is_failed_sequence(sequence):
        return sequence in failed_configurations

    speedups = []
    step = 0

    while len(speedups) < N_MEASURE:
        step += 1
        if step > 10:
            print('current configuration failed')
            failed_configurations.append(independent)
            while True:
                independent = generate_opts(independent)
                if not is_failed_sequence(independent):
                    break

            step = 0
            speedups = []
            continue

        os.system(cmd4)
        print(_compile_with((',' if FLAG_MODE == 'llvm' else ' ').join(independent)))
        os.system(_compile_with((',' if FLAG_MODE == 'llvm' else ' ').join(independent)))
        begin = time.time()
        print(cmd5)
        ret = os.system(cmd5)
        if os.waitstatus_to_exitcode(ret) in (124, 137):   # killed by timeout
            print('TIMEOUT: tuned build exceeded the run time limit; speedup := 0')
            return 0.0
        if ret != 0:   # build failure or crash, no retry
            print('FAILED: tuned build did not run (exit status %d); speedup := 0' % os.waitstatus_to_exitcode(ret))
            return 0.0
        print(ret)
        end = time.time()
        de = end - begin
        if CHECK_CMD and os.system(CHECK_CMD) != 0:   # not timed
            print('INVALID OUTPUT: tuned build does not reproduce the -O3 output; speedup := 0')
            return 0.0
        os.system(cmd4)
        os.system(cmd3)
        begin = time.time()
        os.system(cmd5)
        end = time.time()
        nu = end - begin

        print('nu:' + str(nu) + ' de:' + str(de) + ' val:' + str(nu / de))
        speedups.append(nu / de)

    print(speedups)
    return -np.median(speedups)


def main():
    training_indep = []
    indep = []
    dep = []
    ts = []
    steps = 0
    b = time.time()
    ts.append(time.time() - b)
    best_speedup = 0
    while (ts[-1] < TIME_BUDGET):
        steps += 1
        x = random.randint(0, 2 ** len(options))
        if x not in training_indep:
            training_indep.append(x)
            comb = bin(x).replace('0b', '')
            comb = '0' * (len(options) - len(comb)) + comb
            conf = []
            for k, s in enumerate(comb):
                if s == '1':
                    conf.append(1)
                else:
                    conf.append(0)
            indep.append(conf)
            dep.append(get_objective_score(conf))
            ts.append(time.time() - b)

            cur_speedup = dep[-1]
            if cur_speedup < best_speedup:
                best_speedup = cur_speedup
            ss = ' step {}, time {}, cur_sequence {}, best_speedup {}'.format(str(steps), str(round(ts[-1])),
                                                                              str(cur_speedup), str(best_speedup))
            write_log(ss, LOG_DIR)

    print('time:' + str(time.time() - b))
    objectives = [[x, dep[i]] for i, x in enumerate(indep)]

    return [x[1] for x in objectives], ts


if __name__ == '__main__':
    stats = []
    times = []

    for i in range(begin2end): 
        dep, ts = main()
        stats.append(dep)
        times.append(ts)

    vals = [] 
    for j, v_tmp in enumerate(stats):
        max_s = 0
        for i, v in enumerate(v_tmp):
            max_s = min(max_s, v)
            v_tmp[i] = max_s

    print(stats)
 
    for i in range(min(iters, min(len(t) for t in times), min(len(s_) for s_ in stats))):
        tmp = []
        for j in range(begin2end):
            tmp.append(times[j][i])
        vals.append(-np.mean(tmp))
  
    print(vals)

    vals = []
    for i in range(min(iters, min(len(t) for t in times), min(len(s_) for s_ in stats))):
        tmp = []
        for j in range(begin2end):
            tmp.append(stats[j][i])
        vals.append(-np.mean(tmp))

    print(vals)

    vals = []
    for i in range(min(iters, min(len(t) for t in times), min(len(s_) for s_ in stats))):
        tmp = []
        for j in range(begin2end):
            tmp.append(stats[j][i])
        vals.append(-np.std(tmp))

    print(vals)
