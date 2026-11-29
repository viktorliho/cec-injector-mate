# Installing from GitHub Releases

The publisher's initial distribution point is the Releases page of
viktorliho/cec-injector-mate. Select the announced version and download
**Install-Mate.desktop**. In SteamOS Desktop Mode open it as the desktop user.
If Plasma asks, allow execution of this downloaded application after checking
its origin. Review the version, device, Decky location and installation plan;
authorize the system changes using the normal local administrator prompt.

The single file contains the exact compressed installer archive as inert data,
the public verification key and a small Python bootstrap. No downloads or
package manager are needed during installation. It verifies the archive
SHA-256, rejects unsafe archive entries, validates component identities and
hashes, and verifies the signatures of kit.json and mate-install.py before
asking to enroll the key. Existing conflicting keys stop installation. Across
sudo the installer rechecks the entry bytes under the enrolled key and verifies
the payload in private staging. Reopen the same installer for maintenance.

Trusting the download is the first executable-code decision. Someone controlling
the GitHub account, release or locally saved launcher could replace both code
and its initial key. Same-origin checksums detect changes against the expected
bytes; they give no independent proof of the publisher. Keep the maintainer
account protected and review release changes. Advanced users with an already
authenticated public key can verify release.sig over release.json and compare
the launcher's SHA-256 with the signed auxiliary digest before opening it.
The standalone verify-first-install.py also accepts the maintenance archive,
signed release metadata and that key's fingerprint. These are optional paths.
