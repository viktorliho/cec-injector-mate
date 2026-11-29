#include "sender_identity.h"

#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <memory>
#include <poll.h>
#include <string_view>

namespace cec_injector::mate::frontend_linux {
namespace {
constexpr char broker[] = "org.freedesktop.DBus";
}

UnitLookup pidfd_unit_lookup() {
  // libsystemd is a linked dependency. Its pidfd login API is optional (253+).
  static const auto lookup = reinterpret_cast<UnitLookup>(dlsym(RTLD_DEFAULT, "sd_pidfd_get_unit"));
  return lookup;
}

bool live_loader_process(int process_fd, UnitLookup lookup) {
  if (!lookup || process_fd < 0) return false;
  char* unit = nullptr;
  if (lookup(process_fd, &unit) < 0) return false;
  std::unique_ptr<char, decltype(&std::free)> owned(unit, std::free);
  if (!unit || std::string_view(unit) != "plugin_loader.service") return false;
  pollfd process{process_fd, POLLIN, 0};
  return poll(&process, 1, 0) == 0;
}

bool verified_loader_reply(sd_bus_message* reply, uid_t expected_uid, UnitLookup lookup) {
  if (!reply || !lookup) return false;
  const char* sender = sd_bus_message_get_sender(reply);
  if (!sender || std::strcmp(sender, broker) != 0 ||
      !sd_bus_message_has_signature(reply, "a{sv}") ||
      sd_bus_message_enter_container(reply, 'a', "{sv}") <= 0) return false;
  int process_fd = -1;
  bool matched_uid = false;
  int r;
  while ((r = sd_bus_message_enter_container(reply, 'e', "sv")) > 0) {
    const char* key = nullptr;
    if (sd_bus_message_read(reply, "s", &key) <= 0) return false;
    if (std::strcmp(key, "UnixUserID") == 0) {
      uint32_t uid;
      if (matched_uid || sd_bus_message_read(reply, "v", "u", &uid) <= 0 ||
          uid != expected_uid) return false;
      matched_uid = true;
    } else if (std::strcmp(key, "ProcessFD") == 0) {
      if (process_fd >= 0 || sd_bus_message_read(reply, "v", "h", &process_fd) <= 0)
        return false;
    } else if (sd_bus_message_skip(reply, "v") <= 0) return false;
    if (sd_bus_message_exit_container(reply) < 0) return false;
  }
  return r == 0 && sd_bus_message_exit_container(reply) >= 0 && matched_uid &&
         live_loader_process(process_fd, lookup);
}

bool loader_sender(sd_bus_message* call, uid_t expected_uid) {
  const auto lookup = pidfd_unit_lookup();
  const char* sender = sd_bus_message_get_sender(call);
  if (!lookup || !sender || sender[0] != ':' || sd_bus_service_name_is_valid(sender) <= 0)
    return false;
  // The broker assigns unique names for the lifetime of this bus. Use the
  // incoming header and the same connection. A vanished owner fails the call.
  sd_bus_message* reply = nullptr;
  if (sd_bus_call_method(sd_bus_message_get_bus(call), broker, "/org/freedesktop/DBus",
                         broker, "GetConnectionCredentials", nullptr, &reply, "s", sender) < 0)
    return false;
  std::unique_ptr<sd_bus_message, decltype(&sd_bus_message_unref)> owned(reply, sd_bus_message_unref);
  return verified_loader_reply(reply, expected_uid, lookup);
}

}  // namespace cec_injector::mate::frontend_linux
