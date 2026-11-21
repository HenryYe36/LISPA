import os,sys
import random, time, copy,subprocess, argparse
import math, shutil, tempfile
from sklearn.ensemble import RandomForestRegressor
import numpy as np
from scipy.stats import norm

TIME_BUDGET = 6100       # set from the command line in __main__
COMPILE_TMPL = ''        # '{gcc} {opt} {flags} ...'
BASELINE_CMD = ''        # -O3 build
RUN_CMD = './__run 1'
CLEAN_CMD = 'rm -rf *.o *.I *.s a.out'
CHECK_CMD = ''
N_MEASURE = 5            # paired (tuned, -O3) runs, median used


def write_log(ss, file):
    """ Write to log """
    with open(file, 'a') as log:
        log.write(ss + '\n')

def execute_terminal_command(command):
    """ Execute command """
    try:
        result = subprocess.run(command, shell=True, capture_output=True, text=True)
        if result.returncode == 0:
            if result.stdout:
                print("命令输出：")
                print(result.stdout)
        else:
            if result.stderr:
                print("错误输出：")
                print(result.stderr)
    except Exception as e:
        print("执行命令时出现错误：", str(e))

def _stash(src, before, dst):
    """ Move files the build added to src into dst, return their names. """
    os.makedirs(dst, exist_ok=True)
    made = sorted(set(os.listdir(src)) - before)
    for f in made:
        shutil.move(os.path.join(src, f), os.path.join(dst, f))
    return made

def _restore(stash, files, src):
    """ Copy a stashed build back into src. """
    for f in files:
        p, q = os.path.join(stash, f), os.path.join(src, f)
        if os.path.isdir(p):
            shutil.rmtree(q, ignore_errors=True)
            shutil.copytree(p, q, symlinks=True)
        else:
            shutil.copy2(p, q)

def get_objective_score(independent, k_iter, SOURCE_PATH, GCC_PATH, INCLUDE_PATH, EXEC_PARAM, LOG_FILE, all_flags):
    """ Median speedup of -O2 + flags over -O3 across N_MEASURE paired runs, 0 if a build fails.
    Each build is compiled once and copied back before every run, so run_cmd works whatever the binary is called.
    """
    opt = ''
    for i in range(len(independent)):
        if independent[i]:
            opt = opt + all_flags[i] + ' '
        else:
            negated_flag_name = all_flags[i].replace("-f", "-fno-", 1)
            opt = opt + negated_flag_name + ' '

    clean = CLEAN_CMD
    tuned = COMPILE_TMPL.format(gcc=GCC_PATH, opt="-O2", flags=opt)
    base = BASELINE_CMD or COMPILE_TMPL.format(gcc=GCC_PATH, opt="-O3", flags="")
    stash = tempfile.mkdtemp(prefix="pdcat_")
    opt_dir, o3_dir = os.path.join(stash, "opt"), os.path.join(stash, "o3")

    def finish(score):
        os.system(f"cd {SOURCE_PATH} && {clean}")
        for f in set(opt_files) | set(o3_files):
            p = os.path.join(SOURCE_PATH, f)
            if os.path.isdir(p):
                shutil.rmtree(p, ignore_errors=True)
            elif os.path.lexists(p):
                os.remove(p)
        shutil.rmtree(stash, ignore_errors=True)
        return score

    # build each once
    os.system(f"cd {SOURCE_PATH} && {clean}")
    before = set(os.listdir(SOURCE_PATH))
    rc_opt = os.system(f"cd {SOURCE_PATH} && {tuned}")
    opt_files = _stash(SOURCE_PATH, before, opt_dir)
    os.system(f"cd {SOURCE_PATH} && {clean}")
    rc_o3 = os.system(f"cd {SOURCE_PATH} && {base}")
    o3_files = _stash(SOURCE_PATH, before, o3_dir)
    if rc_opt != 0 or rc_o3 != 0:
        print(f"[iter {k_iter}] build failed (opt rc={rc_opt}, O3 rc={rc_o3}) -> speedup 0.0")
        return finish(0.0)

    speedups = []
    for _ in range(N_MEASURE):
        _restore(opt_dir, opt_files, SOURCE_PATH)
        time_start = time.time()
        os.system(f"cd {SOURCE_PATH} && {RUN_CMD} >/dev/null 2>&1")
        time_c = time.time() - time_start   # time opt
        if CHECK_CMD and os.system(f"cd {SOURCE_PATH} && {CHECK_CMD}") != 0:   # not timed
            print("INVALID OUTPUT: tuned build does not reproduce the -O3 output; speedup := 0")
            return finish(0.0)

        _restore(o3_dir, o3_files, SOURCE_PATH)
        time_o3 = time.time()
        os.system(f"cd {SOURCE_PATH} && {RUN_CMD} >/dev/null 2>&1")
        time_o3_c = time.time() - time_o3   # time o3

        if time_c > 0:
            speedups.append(time_o3_c / time_c)

    if not speedups:
        return finish(0.0)
    med = float(np.median(speedups))
    print(f"[iter {k_iter}] speedups {[round(s, 4) for s in speedups]} median {med:.4f}")
    return finish(med)

def extract_sequences_from_file(file_path):
    """
    Obtain sequences with speedup > 1.0
    data: 0,1,1,0,...,1
    return: list[list[int]]
    """
    extracted_sequences = []
    with open(file_path, 'r') as file:
        for line in file:
            sequence = [int(x) for x in line.split(',')]
            extracted_sequences.append(sequence)
    return extracted_sequences


def read_flags_from_file(file_path):
    """
    obtain all flags
    """

    with open(file_path) as f:
        flags = [line.strip() for line in f if line.strip()]
    return flags

def parse_constraints(file_path):
    strong_dependency = []
    weak_dependency = []
    synergistic_relationship = []
    current_category = None
    with open(file_path, 'r') as file:
        lines = file.readlines()
    for line in lines:
        line = line.strip()
        if line.startswith("Strong dependency:"):
            current_category = "strong_dependency"
        elif line.startswith("Weak dependency:"):
            current_category = "weak_dependency"
        elif line.startswith("Synergistic relationship:"):
            current_category = "synergistic_relationship"
        elif line:
            if "->" in line:
                constraints = [item.strip() for item in line.replace("->", ",").split(",")]
            elif "and" in line:
                constraints = [item.strip() for item in line.replace("and", ",").split(",")]
            else:
                continue
            if current_category == "strong_dependency":
                strong_dependency.append(constraints)
            elif current_category == "weak_dependency":
                weak_dependency.append(constraints)
            elif current_category == "synergistic_relationship":
                synergistic_relationship.append(constraints)
    return {
        "strong_dependency": strong_dependency,
        "weak_dependency": weak_dependency,
        "synergistic_relationship": synergistic_relationship
    }


class PDCAT:
    def __init__(self, a, b, c, get_objective_score, source_path, gcc_path, include_path, exec_param, log_file, flags, seqs, constraints, permax, permin):
        """
        :param a: parameter of initial process
        :param b: parameter of initial process
        :param c: parameter of tuning process
        :param get_objective_score: obtain true speedup
        :param source_path: program's path
        :param gcc_path: gcc's path
        :param include_path: header file for program
        :param exec_param: exection paramter
        :param log_file: record results
        :param flags: all flags
        :param seqs: all initial tuning sequences
        :param constraints: three type constraints
        :param permax: best performance
        :param permax: lowest performance
        """
        self.a = a
        self.b = b
        self.c = c
        self.proini = []
        self.get_objective_score = get_objective_score
        self.SOURCE_PATH = source_path
        self.GCC_PATH = gcc_path
        self.INCLUDE_PATH = include_path
        self.EXEC_PARAM = exec_param
        self.LOG_FILE = log_file
        self.all_flags = flags
        self.initial_seqs = seqs
        self.initial_pro = self.Obtain_initial_pro()
        self.constraints = constraints
        self.permax = permax
        self.permin = permin

    def constraints_check(self, seq):
        """
        检查 seq 是否违反强依赖、弱依赖或协同关系约束
        若违反任何一种，返回 True（表示存在问题）
        """
        flag_index = {flag: idx for idx, flag in enumerate(self.all_flags)}

        # Strong dependcy
        for a, b in self.constraints['strong_dependency']:
            if a in flag_index and b in flag_index:
                if seq[flag_index[a]] == 0 and seq[flag_index[b]] == 1:
                    return True

        # Weak dependcy
        for a, b in self.constraints['weak_dependency']:
            if a in flag_index and b in flag_index:
                if seq[flag_index[a]] == 1 and seq[flag_index[b]] == 0:
                    return True

        # Synergistic relationship
        for a, b in self.constraints['synergistic_relationship']:
            if a in flag_index and b in flag_index:
                if seq[flag_index[a]] + seq[flag_index[b]] == 1:
                    return True

        return False

    def Obtain_initial_pro(self):
        cal = np.array(self.initial_seqs)
        x = cal.sum(axis=0)
        D = cal.shape[0]
        alpha = 1
        beta = 1
        alpha_post = alpha + x
        beta_post = beta + D - x
        posterior_means = alpha_post / (alpha_post + beta_post)
        expored_flag_pro = posterior_means[42:] #common flags are 42 (162 pool)
        return expored_flag_pro

    def transProbtoflags(self, prob):
        """
        Enable flags as enable probabilities
        """
        enable_state = []
        for p in prob:
            if random.random() < p:
                enable_state.append(1)
            else:
                enable_state.append(0)
        return enable_state

    def run(self):
        ts = []   # time consumption
        res = []  # speedup for different flag combinations
        seqs = [] # different flag combinations
        ts.append(0)
        time_zero = time.time()
        Es = []
        common_flags =  [1] * 42 # -O1 flag number (162 pool)
        current_pro = copy.deepcopy(self.initial_pro)
        min_thresh = 0.1
        last_log_time = 0.0
        while ts[-1] < TIME_BUDGET:
            explored_flags = self.transProbtoflags(current_pro)
            seq = common_flags + explored_flags
            while(self.constraints_check(seq)):
                explored_flags = self.transProbtoflags(current_pro)
                seq = common_flags + explored_flags
            E = 0.0
            seqs.append(seq)
            temp = self.get_objective_score(seq, len(ts), SOURCE_PATH=self.SOURCE_PATH, GCC_PATH=self.GCC_PATH, INCLUDE_PATH=self.INCLUDE_PATH, EXEC_PARAM=self.EXEC_PARAM, LOG_FILE=self.LOG_FILE, all_flags=self.all_flags)
            res.append(temp)
            E = (temp - self.permin) / (self.permax - self.permin)
            Es.append(E)
            avg = sum(Es)/len(Es)
            diff = abs(E - avg)
            old_pro = current_pro.copy()
            if E > avg:
                for i in range(len(current_pro)):
                    if (explored_flags[i] == 1):
                        current_pro[i] = old_pro[i] + self.c * (1 - old_pro[i]) * diff
                    else:
                        current_pro[i] = old_pro[i] - self.c * old_pro[i] * diff
                    if current_pro[i] < min_thresh:
                        current_pro[i] = self.initial_pro[i]
            else:
                for i in range(len(current_pro)):
                    if(explored_flags[i] == 1):
                        current_pro[i] = old_pro[i] - self.c * old_pro[i] * diff
                    else:
                        current_pro[i] = old_pro[i] + self.c * (1 - old_pro[i]) * diff
                    if current_pro[i] < min_thresh:
                        current_pro[i] = self.initial_pro[i]
            time_now = time.time()
            ts.append(time_now-time_zero)
            best_result = max(res)
            best_seq = seqs[res.index(best_result)]
            if ts[-1] - last_log_time >= 20:
                ss = '{}: cur-best {}, cur-best-seq {}'.format(str(round(ts[-1])), str(best_result), str(best_seq))
                write_log(ss, self.LOG_FILE)
                last_log_time = ts[-1]



if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="PDCAT: preference-driven compiler autotuning (invoked by run_lispa.py)")
    parser.add_argument("--log_file", type=str, required=True, help="log file name")
    parser.add_argument("--log_dir", type=str, default="log")
    parser.add_argument("--source_path", type=str, required=True, help="benchmark directory (compile/run cwd)")
    parser.add_argument("--gcc_path", type=str, required=True, help="compiler executable")
    parser.add_argument("--flag_path", type=str, required=True, help="tuning flags file")
    parser.add_argument("--sequences_path", type=str, required=True, help="initial tuning data")
    parser.add_argument("--constraints_path", type=str, required=True, help="three types of flag constraints")
    parser.add_argument("--permax", type=float, required=True, help="best performance of generated sequences")
    parser.add_argument("--permin", type=float, required=True, help="lowest performance of generated sequences")
    parser.add_argument("--compile_tmpl", type=str, required=True, help='tuned build, e.g. "{gcc} {opt} {flags} *.c -o a.out -lm"')
    parser.add_argument("--baseline_cmd", type=str, default="", help="-O3 reference build (default: compile_tmpl with -O3)")
    parser.add_argument("--run_cmd", type=str, default="./__run 1")
    parser.add_argument("--clean_cmd", type=str, default="rm -rf *.o *.I *.s a.out")
    parser.add_argument("--check_cmd", type=str, default="", help="output check after each tuned run (exit 0 = valid)")
    parser.add_argument("--time_budget", type=int, default=6000, help="wall-clock budget in seconds")
    parser.add_argument("--n_measure", type=int, default=5, help="paired (tuned, -O3) runs per configuration (median)")
    args = parser.parse_args()

    all_flags = read_flags_from_file(args.flag_path)
    all_constraints = parse_constraints(args.constraints_path)
    good_sequence = extract_sequences_from_file(args.sequences_path)
    pdcat_params = {}
    pdcat_params['get_objective_score'] = get_objective_score
    pdcat_params['a'] = 1
    pdcat_params['b'] = 1
    pdcat_params['c'] = 0.5
    pdcat_params['source_path'] = args.source_path
    pdcat_params['gcc_path'] = args.gcc_path
    pdcat_params['include_path'] = ''
    pdcat_params['exec_param'] = ''
    LOG_DIR = args.log_dir + os.sep
    os.makedirs(LOG_DIR, exist_ok=True)
    LOG_FILE = os.path.abspath(LOG_DIR + args.log_file)
    globals()['TIME_BUDGET'] = args.time_budget + 100   # slack for the last checkpoint
    globals()['COMPILE_TMPL'] = args.compile_tmpl
    globals()['BASELINE_CMD'] = args.baseline_cmd
    globals()['RUN_CMD'] = args.run_cmd
    globals()['CLEAN_CMD'] = args.clean_cmd
    globals()['CHECK_CMD'] = args.check_cmd
    globals()['N_MEASURE'] = args.n_measure
    pdcat_params['log_file'] = LOG_FILE
    pdcat_params['flags'] = all_flags
    pdcat_params['seqs'] = good_sequence
    pdcat_params['constraints'] = all_constraints
    pdcat_params['permax'] = args.permax
    pdcat_params['permin'] = args.permin
    pd = PDCAT(**pdcat_params)
    pd.run()
