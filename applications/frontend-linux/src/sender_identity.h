#pragma once

#include <systemd/sd-bus.h>
#include <sys/types.h>

namespace cec_injector::mate::frontend_linux {

// The descriptor is borrowed from the credentials reply. Keep the message
// alive throughout the check. No process lookup accepts a numeric PID.
using UnitLookup = int (*)(int, char**);
UnitLookup pidfd_unit_lookup();
bool live_loader_process(int process_fd, UnitLookup lookup);
bool verified_loader_reply(sd_bus_message* reply, uid_t expected_uid, UnitLookup lookup);
bool loader_sender(sd_bus_message* call, uid_t expected_uid);

}  // namespace cec_injector::mate::frontend_linux
