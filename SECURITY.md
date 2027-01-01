# Security Policy

## Supported Versions

Security fixes are provided for the latest stable release (and active beta pre-releases targeting the next release).

| Version | Supported |
| :--- | :---: |
| `1.5.x` | :white_check_mark: |
| `< 1.5.0` | :x: |

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub issues.

Instead, report them privately using **[GitHub Security Advisories](https://github.com/R91g/arotherm-genia-ebusd/security/advisories/new)** on this repository.

Please include:
- A clear description of the vulnerability and potential impact.
- Steps to reproduce (or a minimal configuration / payload).
- Affected version(s).

I will acknowledge receipt as soon as possible and work on a fix and coordinated release before public disclosure.

## Security Design Notes

- **Local-only runtime:** The Home Assistant integration itself communicates exclusively over the local MQTT broker and optional local eBUSd TCP socket (`127.0.0.1:8888` / add-on hostname). It collects no telemetry and has zero third-party Python dependencies (`requirements: []`). *(Separately, the optional user-invoked `scripts/install_ebusd_csvs.sh` helper downloads CSV files over HTTPS from GitHub.)*
- **Privileged services (`send_hex_command`, `write_parameter`, `read_parameter`, un-anonymized diagnostics):** Human-initiated calls require Home Assistant administrator privileges (`user.is_admin`), while HA system automations remain supported. `send_hex_command` is additionally disabled by default, requires explicit opt-in in integration options, and restricts TCP targets to configured enabled entries.
- **Diagnostic dumps:** Automatically mask hardware serial numbers, barcodes, and identifiers by default (`anonymize: true`) before returning output.
- **Release provenance:** Release ZIP archives built by GitHub Actions include best-effort GitHub SLSA build provenance attestation (`actions/attest-build-provenance`).

## Optional MQTT Broker Hardening (Mosquitto ACL)

In shared LAN setups where multiple IoT devices connect to the same Mosquitto broker, you can optionally restrict write access to your heat-pump eBUS topics (`<prefix>/*/*/set`) using a Mosquitto ACL file so only `ebusd` and `homeassistant` can publish control commands (replace `ebusd` below if you use a custom MQTT prefix):

```text
# eBUSd daemon: full access to its own prefix
user ebusd
topic readwrite ebusd/#

# Home Assistant integration: full access
user homeassistant
topic readwrite #

# Other IoT devices: block access to eBUS control topics
user iot_devices
topic deny ebusd/#
```

*(Physical safety limits — refrigerant pressures, maximum flow temperature, defrost, and compressor protection — are always enforced directly by the heat-pump hardware firmware regardless of MQTT traffic.)*
