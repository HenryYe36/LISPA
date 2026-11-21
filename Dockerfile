# Ubuntu 22.04, Python 3.10.12, LLVM 18.1.8, GCC built from source (one version per image)
#   docker build -t lispa .                                        # GCC 12.2.0 (default)
#   docker build --build-arg GCC_VERSION=11.4.0 -t lispa-gcc11 .   # GCC 11.4.0 (Table IV)
FROM ubuntu:22.04
ARG GCC_VERSION=12.2.0
ENV DEBIAN_FRONTEND=noninteractive

RUN case "$GCC_VERSION" in 12.2.0|11.4.0) ;; \
        *) echo "unsupported GCC_VERSION='$GCC_VERSION' (accepted: 12.2.0, 11.4.0)" >&2; exit 1 ;; esac

# build deps for Python and GCC
RUN apt-get update && apt-get install -y \
        build-essential wget curl ca-certificates gnupg git vim m4 autoconf automake libtool pkg-config \
        bzip2 xz-utils libgmp-dev libmpfr-dev libmpc-dev zlib1g-dev libncurses5-dev libgdbm-dev libnss3-dev \
        libssl-dev libreadline-dev libffi-dev libbz2-dev liblzma-dev libsqlite3-dev \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

# LLVM 18.1.8 for --compiler llvm
RUN wget -qO /etc/apt/trusted.gpg.d/apt.llvm.org.asc https://apt.llvm.org/llvm-snapshot.gpg.key \
    && echo "deb http://apt.llvm.org/jammy/ llvm-toolchain-jammy-18 main" > /etc/apt/sources.list.d/llvm-18.list \
    && apt-get update && apt-get install -y clang-18 llvm-18 \
    && ln -sf /usr/bin/clang-18 /usr/local/bin/clang \
    && ln -sf /usr/bin/opt-18 /usr/local/bin/opt \
    && ln -sf /usr/bin/llc-18 /usr/local/bin/llc \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

# Python 3.10.12, /usr/local/bin comes first on PATH
RUN wget -q https://www.python.org/ftp/python/3.10.12/Python-3.10.12.tgz \
    && tar -xzf Python-3.10.12.tgz && cd Python-3.10.12 \
    && ./configure --enable-optimizations && make -j"$(nproc)" && make altinstall \
    && cd .. && rm -rf Python-3.10.12 Python-3.10.12.tgz \
    && ln -sf /usr/local/bin/python3.10 /usr/local/bin/python3 \
    && ln -sf /usr/local/bin/pip3.10 /usr/local/bin/pip3

# GCC $GCC_VERSION into /usr/local, shadows the system gcc-11
RUN wget -q https://ftp.gnu.org/gnu/gcc/gcc-${GCC_VERSION}/gcc-${GCC_VERSION}.tar.gz \
    && tar -xzf gcc-${GCC_VERSION}.tar.gz && cd gcc-${GCC_VERSION} \
    && ./contrib/download_prerequisites \
    && mkdir build && cd build \
    && ../configure --enable-languages=c,c++ --disable-multilib \
    && make -j"$(nproc)" && make install \
    && cd ../.. && rm -rf gcc-${GCC_VERSION} gcc-${GCC_VERSION}.tar.gz

# pinned Python libraries
COPY requirements.txt /tmp/requirements.txt
RUN pip3 install --no-cache-dir --upgrade pip && pip3 install --no-cache-dir -r /tmp/requirements.txt

RUN gcc --version | head -1 && test "$(gcc -dumpfullversion)" = "$GCC_VERSION" \
    && clang --version | head -1 && python3 --version

WORKDIR /home
CMD ["/bin/bash"]
