import os
import time
import numpy as np
import torch

# compiler-flag benchmark for Bounce, commands are passed in from main.py

import logging
import math
import multiprocessing
import os
import pathlib
from abc import ABC, abstractmethod
from functools import partial
from logging import info
from multiprocessing import Pool
from pathlib import Path
from typing import Optional, Type, Union

import gin
import numpy as np
import torch
from botorch.test_functions import (
    Ackley as BotorchAckley,
    Branin as BotorchBranin,
    DixonPrice as BotorchDixonPrice,
    Griewank as BotorchGriewank,
    Hartmann as BotorchHartmann,
    Levy as BotorchLevy,
    Michalewicz as BotorchMichalewicz,
    Rastrigin as BotorchRastrigin,
    Rosenbrock as BotorchRosenbrock,
    SyntheticTestFunction,
)
from numpy.random import RandomState
from sklearn.svm import SVR

from HDBO_part.bounce.util.benchmark import Parameter, ParameterType, eval_singularity_benchmark
from HDBO_part.bounce.util.data_loading import (
    load_uci_data,
    download_maxsat60_data,
    download_maxsat125_data,
)
from HDBO_part.bounce.util.pest_control import _pest_control_score
from HDBO_part.bounce.util.sat import WCNF


@gin.configurable
class Benchmark(ABC):
    """
    Abstract benchmark function.
    """

    def __init__(
        self,
        parameters: list[Parameter],
        noise_std: Optional[float],
        flip: bool = False,
    ):
        """
        Initialize the benchmark function.

        Args:
            parameters: the parameters of the benchmark (list of `Parameter` objects)
            noise_std: the standard deviation of the noise (0 and `None` mean no noise)
            flip: whether to randomly change the structure of the optimum
        """
        # assert all parameters have unique names
        assert len(set([p.name for p in parameters])) == len(
            parameters
        ), "Duplicate parameter names are not allowed."

        lb = torch.tensor([p.lower_bound for p in parameters])
        ub = torch.tensor([p.upper_bound for p in parameters])

        if not lb.shape == ub.shape or not lb.ndim == 1 or not ub.ndim == 1:
            raise RuntimeError("bounds mismatch")
        if not torch.all(lb < ub):
            raise RuntimeError("out of bounds")
        self.noise_std = noise_std
        """
        the standard deviation of the noise (0 and `None` mean no noise)
        """
        self.parameters: list[Parameter] = parameters
        """
        the parameters of the benchmark (list of `Parameter` objects)
        """
        self._lb_vec = lb
        self._ub_vec = ub

        self.flip = flip
        """
        whether to randomly change the structure of the optimum
        """

    @property
    def dim(self) -> int:
        """

        Returns:
            int: the benchmark dimensionality (in terms of the number of parameters)
        """
        return len(self.parameters)

    @property
    def representation_dim(self) -> int:
        """

        Returns:
            int: the representation dimensionality (in terms of the shape of the representation vector)
        """
        return sum(
            [
                1 if p.type != ParameterType.CATEGORICAL else p.n_realizations
                for p in self.parameters
            ]
        )

    @property
    def lb_vec(self) -> torch.Tensor:
        """

        Returns:
            np.ndarray: the lower bound of the search space of this benchmark (length = benchmark dim)

        """

        # check if benchmark contains only non-categorical parameters
        if not any([p.type == ParameterType.CATEGORICAL for p in self.parameters]):
            return self._lb_vec
        else:
            vec = []
            for p in self.parameters:
                if p.type == ParameterType.CATEGORICAL:
                    vec.extend([0] * p.n_realizations)
                else:
                    vec.append(p.lower_bound)
            return torch.tensor(vec, dtype=torch.double)

    @property
    def ub_vec(self) -> torch.Tensor:
        """

        Returns:
            np.ndarray: the upper bound of the search space of this benchmark (length = benchmark dim)

        """

        # check if benchmark contains only non-categorical parameters
        if not any([p.type == ParameterType.CATEGORICAL for p in self.parameters]):
            return self._ub_vec
        else:
            vec = []
            for p in self.parameters:
                if p.type == ParameterType.CATEGORICAL:
                    vec.extend([1] * p.n_realizations)
                else:
                    vec.append(p.upper_bound)
            return torch.tensor(vec, dtype=torch.double)

    @property
    def fun_name(self) -> str:
        """

        Returns:
            str: the name of this function

        """
        return self.__class__.__name__

    @property
    def is_continuous(self) -> bool:
        """

        Returns:
            bool: whether the benchmark is continuous

        """
        # check if all parameters are continuous
        return all([p.type == ParameterType.CONTINUOUS for p in self.parameters])

    @property
    def is_discrete(self) -> bool:
        """

        Returns:
            bool: whether the benchmark is discrete

        """
        # check if all parameters are non-continuous
        return all([p.type != ParameterType.CONTINUOUS for p in self.parameters])

    @property
    def is_categorical(self) -> bool:
        """

        Returns:
            bool: whether the benchmark is categorical

        """
        # check if all parameters are categorical
        return all([p.type == ParameterType.CATEGORICAL for p in self.parameters])

    @property
    def is_ordinal(self) -> bool:
        """

        Returns:
            bool: whether the benchmark is ordinal

        """
        # check if all parameters are ordinal
        return all([p.type == ParameterType.ORDINAL for p in self.parameters])

    @property
    def is_binary(self) -> bool:
        """

        Returns:
            bool: whether the benchmark is binary

        """
        # check if all parameters are binary
        return all([p.type == ParameterType.BINARY for p in self.parameters])

    @property
    def is_mixed(self) -> bool:
        """

        Returns:
            bool: whether the benchmark is mixed

        """
        # check if all parameters are mixed
        return not self.is_continuous and not self.is_discrete

    @property
    def is_mixed_binary(self) -> bool:
        """

        Returns:
            bool: whether the benchmark is mixed and non-continuous parameters are binary

        """
        # check if benchmark is mixed and non-continuous parameters are binary
        return self.is_mixed and [
            p.type == ParameterType.BINARY
            for p in self.parameters
            if p.type != ParameterType.CONTINUOUS
        ]

    @property
    def n_binary(self) -> int:
        """

        Returns:
            int: the number of binary parameters

        """
        return len([p for p in self.parameters if p.type == ParameterType.BINARY])

    @property
    def n_categorical(self) -> int:
        """

        Returns:
            int: the number of categorical parameters

        """
        return len([p for p in self.parameters if p.type == ParameterType.CATEGORICAL])

    @property
    def n_ordinal(self) -> int:
        """

        Returns:
            int: the number of ordinal parameters

        """
        return len([p for p in self.parameters if p.type == ParameterType.ORDINAL])

    @property
    def n_continuous(self) -> int:
        """

        Returns:
            int: the number of continuous parameters

        """
        return len([p for p in self.parameters if p.type == ParameterType.CONTINUOUS])

    @property
    def n_discrete(self) -> int:
        """

        Returns:
            int: the number of discrete parameters

        """
        return len([p for p in self.parameters if p.type != ParameterType.CONTINUOUS])

    @property
    def binary_indices(self) -> torch.Tensor:
        """

        Returns:
            torch.Tensor: the indices of the binary parameters

        """
        return torch.tensor(
            [i for i, p in enumerate(self.parameters) if p.type == ParameterType.BINARY]
        )

    @property
    def categorical_indices(self) -> torch.Tensor:
        """

        Returns:
            torch.Tensor: the indices of the categorical parameters

        """
        return torch.tensor(
            [
                i
                for i, p in enumerate(self.parameters)
                if p.type == ParameterType.CATEGORICAL
            ]
        )

    @property
    def ordinal_indices(self) -> torch.Tensor:
        """

        Returns:
            torch.Tensor: the indices of the ordinal parameters

        """
        return torch.tensor(
            [
                i
                for i, p in enumerate(self.parameters)
                if p.type == ParameterType.ORDINAL
            ]
        )

    @property
    def continuous_indices(self) -> torch.Tensor:
        """

        Returns:
            torch.Tensor: the indices of the continuous parameters

        """
        return torch.tensor(
            [
                i
                for i, p in enumerate(self.parameters)
                if p.type == ParameterType.CONTINUOUS
            ]
        )

    @property
    def unique_parameter_types(self) -> list[ParameterType]:
        """

        Returns:
            list[ParameterType]: the unique parameter types of this benchmark

        """
        return list(set([p.type for p in self.parameters]))

    def number_of_parameters_of_type(self, parameter_type: ParameterType) -> int:
        """

        Returns:
            int: the number of parameters of a given type

        """
        return len([p for p in self.parameters if p.type == parameter_type])

    def __call__(self, x: torch.Tensor) -> torch.Tensor:
        raise NotImplementedError()


class GCCtest(Benchmark):
    """
    Binary GCC flag / LLVM pass vector, returns -median speedup over -O3 (Bounce minimizes).

    options is the flag order, impactful flags first for LISPA. In gcc mode an off flag becomes -fno-...,
    in llvm mode the on passes are joined into one pipeline. A failed build, crash, timeout or bad output scores 0.
    """

    def __init__(
            self,
            src_dir: str,
            options: list,
            compile_tmpl: str = "{gcc} {opt} {flags} *.c -o a.out -lm",
            run_cmd: str = "./__run 1",
            clean_cmd: str = "rm -rf *.o *.I *.s a.out",
            n_measure: int = 5,
            baseline_cmd: str = "",
            flag_mode: str = "gcc",
            check_cmd: str = "",
    ):
        self.src_dir = src_dir
        self.baseline_cmd = baseline_cmd      # "" = compile_tmpl with -O3
        self.flag_mode = flag_mode
        self.check_cmd = check_cmd            # exit 0 = valid output, "" = no check
        self.options = list(options)
        self.compile_tmpl = compile_tmpl
        self.run_cmd = run_cmd
        self.clean_cmd = clean_cmd
        self.n_measure = int(n_measure)
        os.chdir(src_dir)
        dim = len(self.options)
        parameters = [
            Parameter(name=f"x{i}", type=ParameterType.BINARY, lower_bound=0.0, upper_bound=1.0)
            for i in range(dim)
        ]
        super().__init__(parameters=parameters, noise_std=None)

    def _compile(self, opt, flags):
        return self.compile_tmpl.format(gcc="gcc", opt=opt, flags=flags)

    def __call__(self, x: torch.Tensor) -> torch.Tensor:
        if x.ndim in [0, 1]:
            x = torch.unsqueeze(x, 0)
        assert x.ndim == 2
        assert x.shape[1] == self.dim

        median_speedups = []
        failed_configurations = []

        for _x in x:
            selected_opts = []
            for i in range(self.dim):
                if _x[i].item():
                    selected_opts.append(self.options[i])
                elif self.flag_mode == "gcc":
                    selected_opts.append(self.options[i].replace('-f', '-fno-', 1))
            options_selected = (',' if self.flag_mode == "llvm" else ' ').join(selected_opts)

            speedups = []
            attempts = 0
            max_attempts = 10
            while len(speedups) < self.n_measure:
                attempts += 1
                if attempts > max_attempts:
                    print("Configuration failed after max attempts.")
                    failed_configurations.append(_x.tolist())
                    median_speedups.append(0.0)
                    break

                os.system(self.clean_cmd)
                compile_cmd = self._compile("-O2", options_selected)
                print(f"Running: {compile_cmd}")
                os.system(compile_cmd)
                begin = time.time()
                ret = os.system(self.run_cmd)
                if os.waitstatus_to_exitcode(ret) in (124, 137):   # killed by timeout
                    print("TIMEOUT: tuned build exceeded the run time limit; speedup := 0")
                    median_speedups.append(0.0)
                    break
                if ret != 0:   # build failure or crash, no retry
                    print(f"FAILED: tuned build did not run (exit status {os.waitstatus_to_exitcode(ret)}); speedup := 0")
                    median_speedups.append(0.0)
                    break
                de = time.time() - begin
                print(f"Execution time with options: {de}")
                if self.check_cmd and os.system(self.check_cmd) != 0:   # not timed
                    print("INVALID OUTPUT: tuned build does not reproduce the -O3 output; speedup := 0")
                    median_speedups.append(0.0)
                    break

                os.system(self.clean_cmd)
                os.system(self.baseline_cmd or self._compile("-O3", ""))
                begin = time.time()
                os.system(self.run_cmd)
                nu = time.time() - begin
                print(f"Execution time without options: {nu}")

                if de > 0:
                    speedups.append(nu / de)
                    print(f"Speedup: {speedups[-1]}")

            if len(speedups) >= self.n_measure:
                median_speedups.append(-np.median(speedups))

        return torch.tensor(median_speedups, dtype=torch.float64)
