// Private-bus wire fixtures. The broker identity and unit lookup are injected;
// descriptors and the child exit notification use the real Linux kernel.
#include "../../frontend-linux/src/sender_identity.h"
#include <cstdlib>
#include <cstring>
#include <stdexcept>
#include <fcntl.h>
#include <signal.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>

using namespace cec_injector::mate::frontend_linux;
namespace {
void require(bool ok, const char* message) {
  if (!ok) throw std::runtime_error(message);
}
int loader(int, char** unit) {
  *unit = strdup("plugin_loader.service");
  return 0;
}
pid_t fixture_child;
int exit_during_lookup(int fd, char** unit) {
  require(kill(fixture_child, SIGTERM) == 0 &&
          waitpid(fixture_child, nullptr, 0) == fixture_child, "peer exit during lookup");
  return loader(fd, unit);
}
int other(int, char** unit) {
  *unit = strdup("user@1000.service");
  return 0;
}

bool credentials(sd_bus* bus, const char* sender, uid_t uid, int fd, UnitLookup lookup) {
  sd_bus_message* message = nullptr;
  require(sd_bus_message_new_signal(bus, &message, "/fixture", "test.Fixture", "Credentials") >= 0,
          "create fixture");
  require(sd_bus_message_set_sender(message, sender) >= 0 &&
          sd_bus_message_open_container(message, 'a', "{sv}") >= 0 &&
          sd_bus_message_append(message, "{sv}", "UnixUserID", "u", uid) >= 0 &&
          sd_bus_message_append(message, "{sv}", "ProcessID", "u", uint32_t(getpid())) >= 0,
          "fixture fields");
  if (fd >= 0)
    require(sd_bus_message_append(message, "{sv}", "ProcessFD", "h", fd) >= 0, "fixture fd");
  require(sd_bus_message_close_container(message) >= 0 &&
          sd_bus_message_seal(message, 1, 0) >= 0 &&
          sd_bus_message_rewind(message, true) >= 0, "fixture wire message");
  bool allowed = verified_loader_reply(message, 1000, lookup);
  sd_bus_message_unref(message);
  return allowed;
}
}

void test_sender_identity(const char* address) {
  sd_bus* bus = nullptr;
  const char* unique = nullptr;
  require(sd_bus_new(&bus) >= 0 && sd_bus_set_address(bus, address) >= 0 &&
          sd_bus_set_bus_client(bus, true) >= 0 && sd_bus_start(bus) >= 0 &&
          sd_bus_get_unique_name(bus, &unique) >= 0, "private bus credentials fixture");
  const char* broker = "org.freedesktop.DBus";
  int fd = syscall(SYS_pidfd_open, getpid(), 0);
  require(fd >= 0, "kernel pidfd");
  require(credentials(bus, broker, 1000, fd, loader), "valid credentials");
  require(!credentials(bus, broker, 1001, fd, loader), "mismatched uid");
  require(!credentials(bus, unique, 1000, fd, loader), "foreign credential reply");
  require(!credentials(bus, broker, 1000, fd, other), "same uid outside Loader");
  require(!credentials(bus, broker, 1000, -1, loader), "numeric PID only");
  require(!credentials(bus, broker, 1000, fd, nullptr), "unsupported runtime");
  close(fd);
  require(!live_loader_process(fd, loader), "closed descriptor");

  // Simulate a replacement process with the numeric PID field pointing at our
  // live process and the broker descriptor still referring to the exited peer.
  pid_t child = fork();
  require(child >= 0, "fork");
  if (child == 0) { for (;;) pause(); }
  fixture_child = child;
  fd = syscall(SYS_pidfd_open, child, 0);
  require(fd >= 0, "live peer descriptor");
  require(!credentials(bus, broker, 1000, fd, exit_during_lookup), "exit during lookup denied");
  require(!credentials(bus, broker, 1000, fd, loader), "expired descriptor after unit lookup");
  close(fd);
  fd = open("/dev/null", O_RDONLY | O_CLOEXEC);
  require(fd >= 0 && !live_loader_process(fd, pidfd_unit_lookup()), "ordinary FD denied");
  close(fd);
  sd_bus_flush_close_unref(bus);
}
