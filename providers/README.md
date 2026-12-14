# providers/

The deploy puts the private payment providers here (`providers/package`, by `deps/fetch.sh` at the
tag in `deps/downloads.lock`), and `docker/app.Dockerfile` installs them into the image. A clone has none:
the folder holds only this file, and every payment method of the catalogue is shown as unavailable.
See `docs/PAYMENT_METHODS.md`.
