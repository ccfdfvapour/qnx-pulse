# Source qnxsdp-env.sh (or qnxsdp-env.bat) first. Override QNX_ARCH as needed.
set(CMAKE_SYSTEM_NAME QNX)
set(CMAKE_SYSTEM_VERSION 8.0)
set(QNX_ARCH gcc_ntox86_64 CACHE STRING "qcc target variant, e.g. gcc_ntoaarch64le")
set(CMAKE_C_COMPILER qcc)
set(CMAKE_C_COMPILER_TARGET ${QNX_ARCH})
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)
