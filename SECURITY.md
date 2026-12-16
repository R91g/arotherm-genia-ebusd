# Security Policy

## Supported Versions

Security fixes are provided for the latest stable release (and active beta pre-releases targeting the next release).

| Version | Supported |
| :--- | :---: |
| `1.5.x` *(beta)* | :white_check_mark: |
| `1.4.x` | :white_check_mark: |
| `< 1.4.0` | :x: |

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
