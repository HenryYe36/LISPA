import os, sys
import re
import time
import random
import numpy as np
import copy
from sklearn.ensemble import AdaBoostRegressor
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.ensemble import RandomForestRegressor
from scipy.stats import norm
import math
iters = 120
begin2end = 1
md = int(os.environ.get('MODEL', 1))
fnum = int(os.environ.get('FNUM', 8))
decay = float(os.environ.get('DECAY', 0.5))
scale = float(os.environ.get('SCALE', 10))
offset = float(os.environ.get('OFFSET', 20))



import argparse
_ap = argparse.ArgumentParser(description="BOCA baseline for GCC flag autotuning (paper protocol)")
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
random.seed(456)
np.random.seed(456)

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

def generate_opts(independent):
    result = []
    for k, s in enumerate(independent):
        if s == 1:
            result.append(options[k])
    independent = result

    return independent

def write_log(ss, file):
        with open(file, 'a') as log:
            log.write(ss + '\n')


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


def generate_conf(x):
    comb = bin(x).replace('0b', '')
    comb = '0' * (len(options) - len(comb)) + comb
    conf = []
    for k, s in enumerate(comb):
        if s == '1':
            conf.append(1)
        else:
            conf.append(0)
    return conf

class get_exchange(object):
    def __init__(self, incumbent):
        self.incumbent = incumbent

    def to_next(self, feature_id):
        ans = [0] * len(options)
        for f in feature_id:
            ans[f] = 1
        for f in self.incumbent:
            ans[f[0]] = f[1] 
        return ans

def do_search(train_indep, model, eta, rnum):
    features = model.feature_importances_
    print('features')
    print(features)
    
    b = time.time()
    feature_sort = [[i, x] for i, x in enumerate(features)]
    feature_selected = sorted(feature_sort, key=lambda x: x[1], reverse=True)[:fnum]
    feature_ids = [x[0] for x in feature_sort]
    neighborhood_iterators = []    
    for i in range(2 ** fnum):
        comb = bin(i).replace('0b', '')
        comb = '0' * (fnum - len(comb)) + comb
        inc = []
        for k, s in enumerate(comb):
            if s == '1':
                inc.append((feature_selected[k][0], 1))
            else:
                inc.append((feature_selected[k][0], 0))
        neighborhood_iterators.append(get_exchange(inc))
    print('time1:' + str(time.time() - b))

    s = time.time()
    neighbors = []
    r = 0
    print('rnum:' + str(rnum))
    for i, inc in enumerate(neighborhood_iterators):
        for j in range(1 + int(rnum)):
            selected_feature_ids = random.sample(feature_ids, random.randint(0, len(feature_ids)))
            n = neighborhood_iterators[i].to_next(selected_feature_ids)
            neighbors.append(n)
    print('neighbrslen:'+str(len(neighbors)))
    print('time2:' + str(time.time()-s))
    
    pred = []
    estimators = model.estimators_
    s = time.time()
    for e in estimators:
        pred.append(e.predict(np.array(neighbors)))
    acq_val_incumbent = get_ei(pred, eta)
    print('time3:' + str(time.time()-s))
   
    return [[i, a] for a, i in zip(acq_val_incumbent, neighbors)]

def get_ei(pred, eta):
    pred = np.array(pred).transpose(1, 0)
    m = np.mean(pred, axis=1)
    s = np.std(pred, axis=1)

    def calculate_f():
        z = (eta - m) / s
        return (eta - m) * norm.cdf(z) + s * norm.pdf(z)
    
    if np.any(s == 0.0):
        s_copy = np.copy(s)
        s[s_copy == 0.0] = 1.0
        f = calculate_f()
        f[s_copy == 0.0] = 0.0
    else:
        f = calculate_f()

    return f

def get_nd_solutions(train_indep, training_dep, eta, rnum):
    predicted_objectives = []
    model = RandomForestRegressor()
    
    model.fit(np.array(train_indep), np.array(training_dep))
    estimators = model.estimators_

    pred = []
    for e in estimators:
        pred.append(e.predict(train_indep))
    train_ei = get_ei(pred, eta)

    #get_initial_points
    configs_previous_runs = [(x, train_ei[i]) for i, x in enumerate(train_indep)]
    configs_previous_runs_sorted = sorted(configs_previous_runs, key=lambda x: x[1], reverse=True)

    # do search
    begin = time.time()
    merged_predicted_objectives = do_search(train_indep, model, eta, rnum)
    merged_predicted_objectives = sorted(merged_predicted_objectives, key=lambda x: x[1], reverse=True)
    end = time.time()
    print('search time:' + str(begin - end)) 

    begin = time.time()
    for x in merged_predicted_objectives:
        if x[0] not in train_indep:
            print('no repete time:' + str(time.time() - begin))
            return x[0], x[1]

def get_training_sequence(training_indep, training_dep, testing_indep, rnum):
    return_nd_independent, predicted_objectives = get_nd_solutions(training_indep, training_dep, testing_indep, rnum)
    return return_nd_independent, predicted_objectives

def main():
    training_indep = []
    ts = []
    initial_sample_size = 2
    rnum0 = int(os.environ.get('RNUM', 2 ** 8))
    b = time.time()
    sigma = -scale ** 2 / (2 * math.log(decay))
    while len(training_indep) < initial_sample_size:
        x = random.randint(0, 2 ** len(options))
        x = generate_conf(x)
        if x not in training_indep:
            training_indep.append(x)
            ts.append(time.time() - b)

    training_dep = [get_objective_score(r) for r in training_indep]
    steps = 0
    budget = iters
    result = 1e8

    for i, x in enumerate(training_dep):
        if result > x:
            result = x

    while (ts[-1] < TIME_BUDGET):
        steps += 1
        rnum = rnum0 * math.exp(-max(0, len(training_indep) - offset) ** 2 / (2 * sigma ** 2))
        best_solution, return_nd_independent = get_training_sequence(training_indep, training_dep, result, rnum)
        print(str(round(ts[-1])))
        print('best_solution')
        print(best_solution)
        training_indep.append(best_solution)
        ts.append(time.time() - b)
        best_result = get_objective_score(best_solution)
        print('best_reult')
        print(best_result)
        training_dep.append(best_result)

        if best_result < result:
            result = best_result

        ss = ' step {}, time {}, best_speedup {}: cur_sequence {}'.format(str(steps), str(round(ts[-1])),str(-result), str(best_solution))
        write_log(ss, LOG_DIR)        
    
    return training_dep, ts

if __name__ == '__main__':
    stats = []
    times = []

    for i in range(begin2end):
        dep, ts = main()
        print('middle result')
        print(dep)
        stats.append(dep)
        times.append(ts)
        
    vals = []
    for j, v_tmp in enumerate(stats):
        max_s = 0
        for i, v in enumerate(v_tmp):
            max_s = min(max_s, v)
            v_tmp[i] = max_s

    print(times)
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
