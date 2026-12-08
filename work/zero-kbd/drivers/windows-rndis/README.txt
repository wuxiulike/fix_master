Zero KVM offline Windows RNDIS rescue media
============================================

This package matches only the experimental VID/PID VID_1D6B/PID_0109 used by
the Zero KVM lab net_windows profile. It is not a production USB identity.

Prefer the Windows inbox RNDIS driver when Windows binds it automatically. Run
install.cmd as an administrator only when the inbox driver is present but did
not bind to this experimental device identity. The script installs only the INF
stored beside it and performs no network download.

If Windows driver signature enforcement rejects this INF, stop production
acceptance. Obtain a legitimate VID/PID and a properly signed catalog before
continuing. You must not disable driver signature enforcement to hide a
signature failure.
