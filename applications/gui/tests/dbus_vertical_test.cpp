#include <QApplication>
#include <QDBusArgument>
#include <QDBusConnection>
#include <QDBusInterface>
#include <QDBusConnectionInterface>
#include <QRegularExpression>
#include "../../frontend-linux/src/desktop_authorization.h"
#include <QElapsedTimer>
#include <QLabel>
#include <QThread>

#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <unistd.h>

#include "cec_injector/mate/frontend_linux/linux_dbus_frontend_service.h"
#include "cec_injector/mate/gui/daemon_mate_frontend_backend.h"
#include "cec_injector/mate/gui/main_window.h"

namespace {
using namespace cec_injector::mate;
using namespace cec_injector::mate::frontend;
using namespace cec_injector::mate::frontend_linux;
using namespace cec_injector::mate::gui;

void Check(bool value, const char* message) {
  if (value) return;
  std::cerr << "CHECK failed: " << message << '\n';
  std::exit(1);
}
template <class Predicate> bool Wait(Predicate predicate, int timeout = 3000) {
  QElapsedTimer timer; timer.start();
  while (!predicate() && timer.elapsed() < timeout) {
    QCoreApplication::processEvents(QEventLoop::AllEvents, 20);
    QThread::msleep(5);
  }
  return predicate();
}

// Reference negotiation against the actual QVariant types received over D-Bus.
bool Compatible(const QVariantMap& fields) {
  for (const auto* name : {"api_major", "api_minor", "configuration_schema"})
    if (fields.value(name).userType() != QMetaType::UInt) return false;
  for (const auto* name : {"source_sha", "product_version", "build_identity"})
    if (fields.value(name).userType() != QMetaType::QString ||
        fields.value(name).toString().isEmpty()) return false;
  const auto sha = fields.value("source_sha").toString();
  const auto version = fields.value("product_version").toString();
  const QRegularExpression sha_pattern("^[0-9a-f]{40}$");
  const auto channel = version.contains("-dev+") ? "development" :
                       version.contains("-rc.") ? "candidate" : "stable";
  if (!sha_pattern.match(sha).hasMatch() ||
      fields.value("build_identity").toString() != channel + QString(":") + version + ":" + sha)
    return false;
  const auto features = fields.value("features");
  if (features.userType() != QMetaType::QStringList) return false;
  for (const auto* feature : {"configuration.cas", "actions.async", "events.cec", "status.discovery"})
    if (!features.toStringList().contains(feature)) return false;
  return fields.value("api_major").toUInt() == 1 &&
         fields.value("api_minor").toUInt() >= 1 &&
         fields.value("configuration_schema").toUInt() == 1;
}

struct SessionRecord {
  DeviceId id;
  SessionState state{SessionState::Discovered};
  DeviceStateSnapshot snapshot{{true, true}, {{0x1000}, {4}},
                               {true, false, false, false, true, true}};
  DeviceSessionObserver* observer{};
  OperationResult arm_result{OperationResult::Success};
};
class Session final : public DeviceSession {
 public:
  explicit Session(std::shared_ptr<SessionRecord> record)
      : record_(std::move(record)) {}
  const DeviceId& device_id() const noexcept override { return record_->id; }
  SessionState state() const noexcept override { return record_->state; }
  void set_observer(DeviceSessionObserver* value) override {
    record_->observer = value;
  }
  OperationResult connect() override {
    record_->state = SessionState::Connected;
    if (record_->observer) {
      record_->observer->on_session_state_changed(record_->id, record_->state);
    }
    return OperationResult::Success;
  }
  OperationResult disconnect() override {
    record_->state = SessionState::Disconnected;
    return OperationResult::Success;
  }
  OperationResult refresh_state() override { return OperationResult::Success; }
  DeviceStateSnapshot snapshot() const override { return record_->snapshot; }
  OperationResult power_on_tv() override { return OperationResult::Success; }
  OperationResult standby_tv() override { return OperationResult::Success; }
  OperationResult make_active_source() override { return OperationResult::Success; }
  WakeState query_wake_state() override { return record_->snapshot.wake; }
  OperationResult configure_wake(std::uint16_t) override {
    record_->snapshot.wake.supported = true;
    record_->snapshot.wake.configured = true;
    return OperationResult::Success;
  }
  OperationResult arm_wake() override {
    if (record_->arm_result == OperationResult::Success) {
      record_->snapshot.wake.armed = true;
    }
    return record_->arm_result;
  }
  OperationResult disarm_wake() override {
    record_->snapshot.wake.armed = false;
    return OperationResult::Success;
  }
  WakeReason read_last_wake_reason() override { return {OperationResult::Success, {}}; }
  OperationResult clear_last_wake_reason() override { return OperationResult::Success; }
 private:
  std::shared_ptr<SessionRecord> record_;
};
class Factory final : public DeviceSessionFactory {
 public:
  std::unique_ptr<DeviceSession> create_session(
      const DiscoveredDevice& device,
      const DeviceSessionConfiguration&) override {
    auto record = std::make_shared<SessionRecord>();
    record->id = device.id;
    record->arm_result = next_arm_result;
    next_arm_result = OperationResult::Success;
    records.push_back(record);
    return std::make_unique<Session>(std::move(record));
  }
  void lose_current() {
    auto record = records.back();
    record->state = SessionState::Disconnected;
    Check(record->observer != nullptr, "current session observer");
    record->observer->on_session_state_changed(record->id, record->state);
  }
  OperationResult next_arm_result{OperationResult::Success};
  std::vector<std::shared_ptr<SessionRecord>> records;
};
class Host final : public HostPlatform {
 public:
  bool present{true};
  void set_lifecycle_observer(HostLifecycleObserver*) override {}
  std::vector<DiscoveredDevice> discovered_devices() override {
    if (!present) return {};
    return {{DeviceId("synthetic-ipc-device"), PlatformDeviceLocator("test"),
             "Synthetic IPC Device"}};
  }
  PhysicalAddressResolution resolve_physical_address() override {
    if (!present) return {};
    return {PhysicalAddressStatus::Available, 0x1000};
  }
  OperationResult request_system_suspend() override { return OperationResult::Success; }
  HostPowerState host_power_state() const noexcept override { return HostPowerState::Running; }
  AuthorizationState suspend_authorization() const override { return AuthorizationState::Authorized; }
  AuthorizationState remote_wake_authorization(const DeviceId&) const override { return AuthorizationState::Authorized; }
  OperationResult emit_remote_action(SemanticRemoteAction, RemoteActionState) override { return OperationResult::Success; }
  OperationResult reset_remote_input() override { return OperationResult::Success; }
  OperationResult apply_remote_input_configuration(const RemoteInputConfiguration&) override { return OperationResult::Success; }
};
class Observer final : public MateFrontendObserver {
 public:
  void on_frontend_status_changed(const FrontendStatus& value) override {
    status = value;
    status_history.push_back(value);
    ++statuses;
  }
  void on_frontend_cec_event(const FrontendCecEvent& value) override { event = value; ++events; }
  FrontendActionRequestId completed_id{};
  void on_frontend_action_completed(FrontendActionRequestId id,
      const FrontendActionResult& value) override { completed_id = id; action = value; ++actions; }
  void on_frontend_configuration_changed(const FrontendConfigurationSnapshot& value) override { configuration = value; ++configurations; }
  void on_frontend_configuration_completed(FrontendConfigurationRequestId,
      const FrontendConfigurationResult& value) override { config_result = value; ++config_completions; }
  FrontendStatus status;
  FrontendConfigurationSnapshot configuration;
  FrontendActionResult action;
  FrontendCecEvent event;
  FrontendConfigurationResult config_result;
  std::vector<FrontendStatus> status_history;
  int statuses{}, events{}, actions{}, configurations{}, config_completions{};
};
}  // namespace

void test_sender_identity(const char* address);

int main(int argc, char** argv) {
  QApplication app(argc, argv);
  const auto* address = std::getenv("MATE_TEST_BUS_ADDRESS");
  Check(address, "private bus address");
  test_sender_identity(address);
  const auto directory = std::filesystem::temp_directory_path() /
      ("mate-dbus-vertical-" + std::to_string(::getpid()));
  std::filesystem::create_directory(directory);
  const auto config_path = directory / "config.conf";
  auto initial = production_runtime_defaults();
  std::string error;
  Check(persist_runtime_configuration_atomic(config_path, initial, error), "seed config");

  Host host; Factory factory;
  MateService service(host, factory, {initial.policy, initial.remote});
  Check(service.start() == OperationResult::Success, "service start");
  service.wait_idle();
  RuntimeConfigurationController controller(service,
      std::make_unique<FileRuntimeConfigurationStore>(config_path), initial);
  LinuxDbusFrontendService server(service, controller, true, address);
  Check(server.start() == OperationResult::Success, "D-Bus server start");

  auto connection = QDBusConnection::connectToBus(address, "mate-vertical-client");
  Check(connection.isConnected(), "client bus connection");
  auto second_connection =
      QDBusConnection::connectToBus(address, "mate-vertical-second-client");
  Check(second_connection.isConnected(), "second client bus connection");
  DaemonMateFrontendBackend backend(connection);
  Observer observer; backend.set_observer(&observer);
  DaemonMateFrontendBackend second_backend(second_connection);
  Observer second_observer; second_backend.set_observer(&second_observer);
  Check(Wait([&] { return observer.status.service_available && observer.status.injector_connected; }), "initial real status");
  Check(observer.status.physical_address == 0x1000 && observer.status.logical_address == 4, "PA and logical address");
  Check(observer.status.wake.configured && observer.status.wake.armed,
        "initial Wake maintenance published");

  const auto reconnect_status_start = observer.status_history.size();
  factory.lose_current();
  Check(Wait([&] { return factory.records.size() == 2; }),
        "replacement session created");
  Check(Wait([&] {
          return observer.status_history.size() > reconnect_status_start &&
                 observer.status.injector_connected &&
                 observer.status.wake.configured && observer.status.wake.armed;
        }), "reconnect Wake maintenance published");
  Check(observer.status_history.size() > reconnect_status_start,
        "reconnect emits corrected StatusChanged");

  QDBusInterface raw(kMateBusName, kMateObjectPath, kMateInterface, connection);
  const auto owner = connection.interface()->serviceOwner(kMateBusName).value();
  QDBusInterface pinned(owner, kMateObjectPath, kMateInterface, connection);
  const auto info = pinned.call("GetVersionInfo");
  Check(info.type() == QDBusMessage::ReplyMessage, "version reply");
  auto fields = qdbus_cast<QVariantMap>(info.arguments().front());
  fields["future_optional"] = 17;
  Check(Compatible(fields), "typed compatible version with unknown optional field");
  for (const auto* key : {"source_sha", "build_identity", "features", "product_version", "api_minor"}) {
    auto incomplete = fields;
    incomplete.remove(key);
    Check(!Compatible(incomplete), "missing required metadata");
  }
  for (const auto* key : {"api_major", "configuration_schema", "source_sha", "features"}) {
    auto invalid = fields;
    invalid[key] = QStringLiteral("1");
    Check(!Compatible(invalid), "wrong field type or malformed value");
  }
  for (const auto* key : {"api_major", "configuration_schema", "api_minor"}) {
    auto incompatible = fields;
    incompatible[key] = uint(0);
    Check(!Compatible(incompatible), "unsupported version");
  }
  auto missing_feature = fields;
  missing_feature["features"] = QStringList{"actions.async"};
  Check(!Compatible(missing_feature), "missing required feature");
  Check(eligible_desktop_account(1000,1000,true,true), "configured Loader user");
  Check(!eligible_desktop_account(1001,1000,true,true) &&
        !eligible_desktop_account(1000,1000,false,true) &&
        !eligible_desktop_account(1000,1000,true,false), "restricted Loader grant");
  const auto wake_status_reply = raw.call("GetStatus");
  Check(wake_status_reply.type() == QDBusMessage::ReplyMessage,
        "GetStatus after reconnect");
  const auto wake_status =
      qdbus_cast<QVariantMap>(wake_status_reply.arguments().front());
  Check(wake_status.value("wake_configured").toBool() &&
            wake_status.value("wake_armed").toBool(),
        "GetStatus reports reconnected Wake state");

  factory.next_arm_result = OperationResult::InternalError;
  factory.lose_current();
  Check(Wait([&] {
          return factory.records.size() == 3 &&
                 observer.status.injector_connected &&
                 !observer.status.wake.armed;
        }), "failed reconnect maintenance remains unarmed");
  factory.lose_current();
  Check(Wait([&] {
          return factory.records.size() == 4 && observer.status.wake.armed;
        }), "Wake state recovers after later successful reconnect");

  QCoreApplication::processEvents();
  const auto duplicate_status_count = observer.statuses;
  auto duplicate = factory.records.back();
  duplicate->observer->on_session_state_changed(duplicate->id,
                                                 SessionState::Connected);
  service.wait_idle();
  QCoreApplication::processEvents();
  Check(observer.statuses == duplicate_status_count,
        "duplicate maintenance does not emit unchanged StatusChanged");

  for (int iteration = 0; iteration < 100; ++iteration) {
    const auto expected_records = factory.records.size() + 1;
    const auto expected_statuses = observer.statuses + 1;
    factory.lose_current();
    Check(Wait([&] {
            return factory.records.size() == expected_records &&
                   observer.statuses >= expected_statuses &&
                   observer.status.injector_connected &&
                   observer.status.wake.configured && observer.status.wake.armed;
          }), "100x reconnect Wake publication");
  }

  auto changed = backend.configuration();
  const auto stale_revision = changed.revision;
  changed.configuration.policy.power_on_resume = false;
  Check(backend.request_configuration(changed.revision, changed.configuration) != 0, "configuration request");
  Check(Wait([&] { return observer.config_completions > 0; }), "configuration completion");
  Check(observer.config_result.result == OperationResult::Success, "configuration success");
  Check(Wait([&] {
          return second_observer.configuration.configuration.policy.power_on_resume == false;
        }), "second client receives configuration update");
  auto stale = second_backend.configuration().configuration;
  stale.policy.power_on_boot = false;
  Check(second_backend.request_configuration(stale_revision, stale) != 0,
        "stale client request sent");
  Check(Wait([&] { return second_observer.config_completions > 0; }) &&
            second_observer.config_result.result == OperationResult::Rejected,
        "stale concurrent write rejected by revision");
  const auto loaded = load_runtime_configuration(config_path);
  Check(loaded.ok() && !loaded.configuration.policy.power_on_resume, "configuration persisted");

  const auto request_id = backend.request_action(FrontendAction::PowerOnTv);
  Check(request_id != 0, "manual action accepted");
  Check(Wait([&] { return observer.actions == 1; }), "manual action completion");
  Check(observer.completed_id == request_id && second_observer.actions == 0, "completion correlation");
  Check(observer.action.result == OperationResult::Success, "manual action result");
  Check(Wait([&] { return observer.events > 0; }) &&
            observer.event.direction == CecDirection::Transmitted,
        "structured live CEC event");

  Check(raw.call("RequestAction", "raw_opcode").type() == QDBusMessage::ErrorMessage,
        "malformed action rejected");
  Check(raw.call("SetConfiguration", QVariant::fromValue<qulonglong>(
                     backend.configuration().revision), QVariantMap{})
                .type() == QDBusMessage::ErrorMessage,
        "incomplete configuration rejected");

  auto malformed = qdbus_cast<QVariantMap>(raw.call("GetConfiguration").arguments().front());
  const auto base = malformed.value("revision");
  const auto unchanged = raw.call("SetConfiguration", base, malformed);
  Check(unchanged.type() == QDBusMessage::ReplyMessage &&
        unchanged.arguments().at(0).toString() == "success" &&
        unchanged.arguments().at(1) == base, "authoritative no-op revision");
  malformed["power_on_boot"] = QStringLiteral("true");
  Check(raw.call("SetConfiguration", base, malformed).errorName() ==
        "org.freedesktop.DBus.Error.InvalidArgs", "invalid boolean rejected");
  server.stop();
  service.shutdown();
  Check(Wait([&] { return !observer.status.service_available; }), "service loss");
  const auto reloaded = load_runtime_configuration(config_path);
  Check(reloaded.ok(), "reload persisted configuration");
  Host host2; Factory factory2;
  MateService service2(host2, factory2,
                       {reloaded.configuration.policy,
                        reloaded.configuration.remote});
  Check(service2.start() == OperationResult::Success, "daemon restart");
  service2.wait_idle();
  RuntimeConfigurationController controller2(
      service2, std::make_unique<FileRuntimeConfigurationStore>(config_path),
      reloaded.configuration);
  LinuxDbusFrontendService restarted(service2, controller2, true, address);
  Check(restarted.start() == OperationResult::Success, "D-Bus service restart");
  Check(Wait([&] { return observer.status.service_available; }), "service recovery");
  Check(connection.interface()->serviceOwner(kMateBusName).value() != owner, "owner changed");
  Check(pinned.call("GetVersionInfo").type() == QDBusMessage::ErrorMessage, "obsolete owner unreachable");
  Check(backend.configuration().configuration.policy.power_on_resume == false,
        "fresh configuration after recovery");

  auto gui_connection =
      QDBusConnection::connectToBus(address, "mate-vertical-gui-client");
  Check(gui_connection.isConnected(), "GUI client bus connection");
  MainWindow window(
      std::make_unique<DaemonMateFrontendBackend>(gui_connection));
  window.show();
  QCoreApplication::processEvents();
  Check(window.isVisible(), "real GUI constructs against daemon backend");
  window.setLabModeEnabled(true);
  const auto* wake_label = window.findChild<QLabel*>("labWakeState");
  Check(wake_label && wake_label->text() == "Supported, armed",
        "GUI displays reconnected Wake state");
  window.close();
  backend.set_observer(nullptr);
  second_backend.set_observer(nullptr);
  restarted.stop();
  service2.shutdown();
  Host absent;
  absent.present = false;
  MateService empty(absent, factory2, {initial.policy, initial.remote});
  Check(empty.start() == OperationResult::Success, "absent hardware service");
  empty.wait_idle();
  RuntimeConfigurationController empty_controller(empty,
      std::make_unique<FileRuntimeConfigurationStore>(config_path), reloaded.configuration);
  LinuxDbusFrontendService restricted(empty, empty_controller, false, address);
  Check(restricted.start() == OperationResult::Success, "restricted server");
  QDBusInterface read_only(kMateBusName, kMateObjectPath, kMateInterface, connection);
  const auto absent_status = qdbus_cast<QVariantMap>(read_only.call("GetStatus").arguments().front());
  Check(absent_status.value("discovered_device_count").toULongLong() == 0 &&
        !absent_status.value("wake_support_known").toBool() &&
        !absent_status.value("injector_connected").toBool() &&
        !absent_status.value("physical_address_available").toBool() &&
        !absent_status.value("logical_address_available").toBool() &&
        absent_status.value("physical_address").toUInt() == 0xffff &&
        absent_status.value("logical_address").toUInt() == 0xff, "unavailable addresses and Wake");
  if (qEnvironmentVariableIsSet("MATE_TEST_UNAUTHORIZED")) {
    Check(read_only.call("SetConfiguration", base, malformed).errorName() ==
          "org.freedesktop.DBus.Error.AccessDenied", "unauthorized configuration");
    Check(read_only.call("RequestAction", "power_on_tv").errorName() ==
          "org.freedesktop.DBus.Error.AccessDenied", "unauthorized action");
  }
  for (const auto* getter : {"GetVersionInfo", "GetCapabilities", "GetConfiguration"})
    Check(read_only.call(getter).type() == QDBusMessage::ReplyMessage, "unrestricted read");
  if (geteuid() == 0 || qEnvironmentVariableIsSet("MATE_TEST_WHEEL")) {
    Check(read_only.call("RequestAction", "unknown").errorName() ==
          "org.freedesktop.DBus.Error.InvalidArgs", "administrative sender passes authorization before parsing");
  }
  restricted.stop();
  empty.shutdown();
  QDBusConnection::disconnectFromBus("mate-vertical-client");
  QDBusConnection::disconnectFromBus("mate-vertical-second-client");
  QDBusConnection::disconnectFromBus("mate-vertical-gui-client");
  std::filesystem::remove_all(directory);
}
