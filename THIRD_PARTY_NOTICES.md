# Third-party notices

Planner's application source in this repository is original work authored by the project maintainer and is licensed under the MIT License.

## Runtime and build components

- **Python:** the container uses the official `python:3.12-slim` base image. Python and the base image retain their own licences and notices.
- **Application backend:** Python standard library; no third-party Python package installation is required by the supplied application.
- **Frontend:** HTML, CSS and browser-native JavaScript; no frontend package manager or third-party runtime library is required by this source package.
- **Database:** SQLite through Python's standard-library `sqlite3` module.

The MIT License included with this repository applies to Planner's own source, not to these third-party components. Consult the relevant upstream distribution for their licences and notices.
