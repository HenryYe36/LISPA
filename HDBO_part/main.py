"""One LISPA (or vanilla Bounce) repetition, called by run_lispa.py.

--flags_order: {"order": [...], "head_width": N}, the N impactful flags first. LISPA bins the flags in order,
11 per bin (the first ceil(N / 11) bins hold the impactful flags: the head bins), and WS_ROWS initial points turn the
head bins on.
--vanilla: plain Bounce with random bins and a random initial design.
"""
import argparse
import json
import logging
import math
import os
import pathlib
import pickle
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # repo root, HDBO_part is imported as a package
from HDBO_part.bounce.gccbench import GCCtest
from HDBO_part.bounce.gccbounce import Bounce
from HDBO_part.bounce.util.printing import BOUNCE_NAME

N_INIT = 20                             # initial points
WS_ROWS = N_INIT // 4                   # warm-start points with the head bins on
VANILLA_BINS = {"gcc": 4, "llvm": 5}    # initial bins for vanilla Bounce
BATCH_SIZE = 4
NEW_BINS_ON_SPLIT = 2
MAX_EVALUATIONS = 1000
BUDGET_SLACK = 100                      # seconds, lets the last checkpoint finish

if __name__ == "__main__":
    then = time.time()
    parser = argparse.ArgumentParser(prog=BOUNCE_NAME, description="LISPA / Bounce runner for compiler flag autotuning")
    parser.add_argument('--src_dir', required=True, help='benchmark directory (compile/run cwd)')
    parser.add_argument('--flags_order', required=True, help='JSON: {"order": [...], "head_width": N}')
    parser.add_argument('--compile_tmpl', required=True, help='tuned build, with {gcc} {opt} {flags}')
    parser.add_argument('--baseline_cmd', required=True, help='-O3 reference build')
    parser.add_argument('--run_cmd', required=True)
    parser.add_argument('--clean_cmd', required=True)
    parser.add_argument('--check_cmd', default="", help='output check after each tuned run (exit 0 = valid)')
    parser.add_argument('--flag_mode', choices=["gcc", "llvm"], default="gcc")
    parser.add_argument('--time_budget', type=int, default=6000, help='wall-clock budget in seconds')
    parser.add_argument('--n_measure', type=int, default=5, help='measurements per configuration (median)')
    parser.add_argument('--vanilla', action='store_true', help='plain Bounce: pool order, no warm-starting')
    parser.add_argument('--output_dir', required=True)
    parser.add_argument('--name', required=True, help='basename for the .txt/.pkl/.csv outputs')
    args = parser.parse_args()

    with open(args.flags_order) as f:
        fo = json.load(f)
    options = fo["order"]
    D = len(options)
    n_impactful = 0 if args.vanilla else int(fo.get("head_width", 0))
    if n_impactful > 0:
        bin_width = Bounce.lispa_bin_width(D)
        init_dim, ws_rows = math.ceil(D / bin_width), WS_ROWS
    else:                   # vanilla, or the analyzer found no impactful flag
        bin_width, init_dim, ws_rows = 0, VANILLA_BINS[args.flag_mode], 0

    output_dir = pathlib.Path(args.output_dir)
    os.makedirs(output_dir, exist_ok=True)
    filename = os.path.join(output_dir, args.name)
    log_file = f'{filename}.txt'
    if os.path.exists(log_file):
        os.remove(log_file)
    logging.root.setLevel(logging.DEBUG)
    logging.getLogger('').addHandler(logging.FileHandler(log_file))
    logging.getLogger('').addHandler(logging.StreamHandler(sys.stdout))
    logging.info(BOUNCE_NAME)
    head_bins = math.ceil(n_impactful / bin_width) if bin_width else 0
    logging.info(f"src_dir={args.src_dir} D={D} n_impactful={n_impactful} n_init={N_INIT} ws_rows={ws_rows} "
                 f"initial_bins={init_dim} bin_width={bin_width or 'random'} head_bins={head_bins} "
                 f"time_budget={args.time_budget}s n_measure={args.n_measure} vanilla={args.vanilla}")
    maximum_number_evaluations_until_input_dim = int(MAX_EVALUATIONS / 5)
    logging.info(f'maximum_number_evaluations_until_input_dim={maximum_number_evaluations_until_input_dim}')

    bounce = None
    try:
        bounce = Bounce(
            benchmark=GCCtest(src_dir=args.src_dir, options=options, compile_tmpl=args.compile_tmpl,
                              run_cmd=args.run_cmd, clean_cmd=args.clean_cmd, n_measure=args.n_measure,
                              baseline_cmd=args.baseline_cmd, flag_mode=args.flag_mode, check_cmd=args.check_cmd),
            number_initial_points=N_INIT,
            initial_target_dimensionality=init_dim,
            number_new_bins_on_split=NEW_BINS_ON_SPLIT,
            maximum_number_evaluations=MAX_EVALUATIONS,
            max_runtime=args.time_budget + BUDGET_SLACK,
            batch_size=BATCH_SIZE,
            results_dir=str(output_dir / "bounce_state"),
            maximum_number_evaluations_until_input_dim=maximum_number_evaluations_until_input_dim,
            max_cholesky_size=1000,
            device="cpu",
            ws_rows=ws_rows,
            head_width=n_impactful,
        )
        logging.info("Starting Bounce optimization...")
        bounce.run()
        logging.info("Bounce optimization completed.")
        logging.info(f"Total time: {time.time() - then:.2f} seconds")
    except Exception as e:
        logging.error(f"An error occurred: {e}", exc_info=True)

    # all evaluated points, fx = -speedup
    if bounce is not None and hasattr(bounce, "x_up_global"):
        try:
            with open(f'{filename}.pkl', 'wb') as f:
                pickle.dump({'x': bounce.x_up_global.numpy(), 'fx': bounce.fx_global.numpy(),
                             'x_down': bounce.x_global.numpy(), 'total_time': time.time() - then,
                             'options': options, 'n_impactful': n_impactful, 'ws_rows': ws_rows}, f)
            np.savetxt(f'{filename}.csv', bounce.fx_global.numpy(), delimiter=',')
        except Exception as e:
            logging.error(f"Could not save results: {e}", exc_info=True)
