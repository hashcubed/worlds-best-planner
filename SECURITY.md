# Security policy

## Supported version

Security fixes should target the latest published release. This project is small and currently does not promise a long-term support window for older versions.

## Important deployment limitation

The application has no authentication, user accounts or permission model. It is not designed to be exposed directly to the public internet. Anyone able to reach its HTTP interface can read, modify and delete the planner's shared data.

Use the default loopback-only binding or keep access within a trusted private network. If a reverse proxy is used, configure its access controls separately. Do not rely on the application itself to authenticate users.

## Reporting a vulnerability

Please do not post exploitable vulnerabilities, private database contents, credentials or sensitive deployment details in public issues.

If GitHub private vulnerability reporting is enabled for the repository, use that feature. Otherwise contact the repository maintainers through the private contact route listed on the repository owner's GitHub profile. Provide a concise description, affected version, impact and reproducible steps without including real personal data.

A public fix or advisory should be coordinated after a mitigation is available. There is no guaranteed response time at this stage.
