find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(MATE_RELEASE_TAG "" CACHE STRING "Verified unified product tag (empty for development)")
set(identity_header "${CMAKE_CURRENT_BINARY_DIR}/mate_build_identity.h")
# Refresh on incremental builds too: HEAD may change without a CMake reconfigure.
add_custom_target(mate-build-identity
    COMMAND "${Python3_EXECUTABLE}" "${PROJECT_SOURCE_DIR}/packaging/release/identity.py"
            --header "${identity_header}" ${MATE_RELEASE_TAG}
    BYPRODUCTS "${identity_header}"
    VERBATIM)
add_library(cec_injector_mate_linux_dbus_frontend
    src/linux_dbus_frontend_service.cpp
    src/sender_identity.cpp)
add_library(CECInjector::MateLinuxDbusFrontend ALIAS
    cec_injector_mate_linux_dbus_frontend)
target_include_directories(cec_injector_mate_linux_dbus_frontend PUBLIC
    ${CMAKE_CURRENT_SOURCE_DIR}/include)
target_link_libraries(cec_injector_mate_linux_dbus_frontend PUBLIC
    CECInjector::MateFrontend PkgConfig::FRONTEND_LIBSYSTEMD Threads::Threads PRIVATE ${CMAKE_DL_LIBS})
target_compile_features(cec_injector_mate_linux_dbus_frontend PUBLIC cxx_std_20)
target_compile_options(cec_injector_mate_linux_dbus_frontend PRIVATE
    -Wall -Wextra -Wpedantic)
find_package(PkgConfig REQUIRED)
pkg_check_modules(FRONTEND_LIBSYSTEMD REQUIRED IMPORTED_TARGET libsystemd)
find_package(Threads REQUIRED)
add_dependencies(cec_injector_mate_linux_dbus_frontend mate-build-identity)
target_include_directories(cec_injector_mate_linux_dbus_frontend PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
