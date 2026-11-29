#pragma once

#include <sys/types.h>

namespace cec_injector::mate::frontend_linux {

// The bus authenticates the UID. The additional checks restrict this exception
// to the installed desktop administrator's Loader process during a local login.
constexpr bool eligible_desktop_account(uid_t sender, uid_t configured,
                                        bool wheel_account, bool local_display) {
  return sender != 0 && sender == configured && wheel_account && local_display;
}

}  // namespace cec_injector::mate::frontend_linux
