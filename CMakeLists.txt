cmake_minimum_required(VERSION 3.24)

project(willow2_mod_manager)

set(UNREALSDK_FLAVOUR WILLOW)
set(EXPLICIT_PYTHON_ARCH win32)
set(EXPLICIT_PYTHON_VERSION 3.15.2)
set(EXPLICIT_PYTHON_HASH_BASE SHA256=09427ba3398e3f318f4f3d865da897d0930ed55df4733973cb89a697742ca335)
set(EXPLICIT_PYTHON_HASH_TEST SHA256=26ef3c9dce1ee38c578583eaab5d440a78938c2285ff3e528a7e8a3db0128547)
set(EXPLICIT_PYTHON_HASH_EMBEDDABLE SHA256=76225458db9d317765e1bf355f05c621c9abd5c64add273bc6345e28eedaadae)

add_subdirectory(libs/pyunrealsdk)

add_subdirectory(libs/pluginloader EXCLUDE_FROM_ALL)
set_target_properties(pluginloader_no_proxy PROPERTIES
    EXCLUDE_FROM_ALL false
    OUTPUT_NAME ddraw
)

install(
    TARGETS
        pluginloader_no_proxy
    RUNTIME DESTINATION
        .exe_folder
)
