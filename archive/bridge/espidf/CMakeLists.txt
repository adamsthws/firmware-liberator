cmake_minimum_required(VERSION 3.16.0)

# The bridge's version, as BRIDGE_VERSION in ../core/helper_core.h and the
# wrapper carry it.
set(PROJECT_VER "5.0.0")
include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(autoflash_bridge)
