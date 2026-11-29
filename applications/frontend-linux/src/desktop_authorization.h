#pragma once

#include <sys/types.h>
#include <string_view>

namespace cec_injector::mate::frontend_linux {

// The bus authenticates the UID. The additional checks restrict this exception
// to the installed desktop administrator's Loader process during a local login.
constexpr bool desktop_mutation_allowed(uid_t sender, uid_t configured,
                                        bool wheel_account, bool local_display,
                                        std::string_view system_unit) {
  return sender != 0 && sender == configured && wheel_account && local_display &&
         system_unit == "plugin_loader.service";
}

}  // namespace cec_injector::mate::frontend_linux
