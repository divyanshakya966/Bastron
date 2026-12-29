%global forgeurl https://github.com/divyanshakya966/Bastron

%global pypi_name bastron

Name:           bastron
Version:        %{?version}%{!?version:1.0.1}
Release:        1%{?dist}
Summary:        Local-first security and engineering toolkit

License:        MIT
URL:            %{forgeurl}
Source0:        %{forgeurl}/archive/%{version}/%{name}-%{version}.tar.gz
BuildArch:      noarch

Requires:       python3 >= 3.10
Requires:       python3-requests
Requires:       python3-rich
%{?systemd_requires}
Recommends:     python3-fastapi
Recommends:     python3-uvicorn
Recommends:     python3-multipart
Recommends:     python3-bandit
Recommends:     python3-pip-audit

BuildRequires:  python3-setuptools
BuildRequires:  python3-wheel
# The test suite imports the runtime dependencies, so they must be present
# for the %check section.
BuildRequires:  python3-requests
BuildRequires:  python3-rich

# The package is architecture independent, so the version specific bytecode
# that the byte-compile scriptlet would generate must not be shipped. Python
# compiles the modules on first import instead.
%global __brp_byte_compile %{nil}
%global __brp_python_bytecompile %{nil}

%if 0%{?fedora}
BuildRequires:  python3-pytest
%endif

%description
Bastron is a local-first assistant for security analysis and software
development. It analyses logs, parses scan output, explains vulnerabilities,
reviews source code, audits dependencies and runs static analysis without
sending data to a third party.

The package installs the "bastron" command. The web dashboard needs the
optional "bastron-web" subpackage.

%package web
Summary:        Bastron web dashboard runtime
Requires:       %{name} = %{version}-%{release}
Requires:       python3-fastapi
Requires:       python3-uvicorn
Requires:       python3-multipart

%description web
The FastAPI and uvicorn runtime required by the Bastron local web
dashboard. Install this package to run "bastron --serve".

%package -n python3-bastron
Summary:        %{summary}
%{?python_provide:%python_provide python3-bastron}
BuildArch:      noarch

%description -n python3-bastron
The Bastron Python package. Most users should install the %{name} package
instead, which provides the "bastron" command.

%prep
%autosetup -n %{name}-%{version}

%build
# The project ships a PEP 517 build. The wheel is produced with the standard
# frontend rather than by calling setup.py directly. Building without
# isolation keeps the build offline and reproducible.
%{__python3} -m pip wheel --no-deps --no-build-isolation \
    --wheel-dir %{_builddir}/wheels .

%install
rm -rf %{buildroot}
mkdir -p %{buildroot}

%{__python3} -m pip install --no-deps --no-compile --no-index \
    --root %{buildroot} \
    --prefix /usr \
    %{_builddir}/wheels/*.whl

# The shell completions, the systemd unit and the environment file are the
# same assets the Debian package installs.
install -d %{buildroot}%{_datadir}/bash-completion/completions
install -m 0644 packaging/completions/bastron.bash \
    %{buildroot}%{_datadir}/bash-completion/completions/bastron

install -d %{buildroot}%{_datadir}/zsh/site-functions
install -m 0644 packaging/completions/_bastron \
    %{buildroot}%{_datadir}/zsh/site-functions/_bastron

install -d %{buildroot}%{_unitdir}
install -m 0644 packaging/systemd/bastron.service \
    %{buildroot}%{_unitdir}/bastron.service

install -d %{buildroot}%{_sysconfdir}/sysconfig
install -m 0644 packaging/systemd/bastron.default \
    %{buildroot}%{_sysconfdir}/sysconfig/bastron

install -d %{buildroot}%{_localstatedir}/lib/bastron
install -d %{buildroot}%{_localstatedir}/lib/bastron/reports
install -d %{buildroot}%{_localstatedir}/log/bastron

install -d %{buildroot}%{_prefix}/lib/tmpfiles.d
install -m 0644 packaging/systemd/bastron.tmpfiles \
    %{buildroot}%{_prefix}/lib/tmpfiles.d/bastron.conf

# The wheel build byte-compiles the modules, but RPM packages ship the
# bytecode through its own build step, so the cached files are removed.
find %{buildroot} -type d -name '__pycache__' -prune -exec rm -rf {} +
find %{buildroot} -type f -name 'direct_url.json' -delete
find %{buildroot} -type f -name 'REQUESTED' -delete

%check
# The suite is hermetic: no live Ollama endpoint and no network access. It
# runs when pytest is available, which is the case on Fedora.
if %{__python3} -c "import pytest" > /dev/null 2>&1; then
    PYTHONPATH=%{_builddir}/%{name}-%{version}/src \
        %{__python3} -m pytest tests/ -q
fi

%pre
getent group bastron > /dev/null || groupadd -r bastron
getent passwd bastron > /dev/null || \
    useradd -r -g bastron -d %{_localstatedir}/lib/bastron \
        -s /sbin/nologin -c "Bastron service account" bastron
exit 0

%post
%systemd_post bastron.service

%preun
%systemd_preun bastron.service

%postun
%systemd_postun_with_restart bastron.service

%files
%license LICENSE
%doc README.md
%{_bindir}/bastron
%{_datadir}/bash-completion/completions/bastron
%{_datadir}/zsh/site-functions/_bastron
%{_unitdir}/bastron.service
%config(noreplace) %{_sysconfdir}/sysconfig/bastron
%{_prefix}/lib/tmpfiles.d/bastron.conf
%attr(750,bastron,bastron) %dir %{_localstatedir}/lib/bastron
%attr(750,bastron,bastron) %dir %{_localstatedir}/lib/bastron/reports
%attr(750,bastron,bastron) %dir %{_localstatedir}/log/bastron

%files web
%{_prefix}/lib/python*/site-packages/bastron/web/

%files -n python3-bastron
%{_prefix}/lib/python*/site-packages/bastron/
%exclude %{_prefix}/lib/python*/site-packages/bastron/web
%{_prefix}/lib/python*/site-packages/bastron-*.dist-info/

%changelog
* Tue Dec 29 2026 Bastron maintainers <noreply@example.invalid> - 1.0.1-1
- Validate configuration with check, add init migration and config permissions.
- Add managed dashboard lifecycle commands and quiet interactive startup.
- Ship the redesigned operator console, workbench tools and report exports.
- Synchronise version metadata, documentation and package versions.

* Mon Dec 07 2026 Bastron maintainers <noreply@example.invalid> - 1.0.0-1
- Package the tool for Fedora and RHEL so that "dnf install bastron"
  provides the "bastron" command.
- Split the dashboard runtime into the bastron-web subpackage.
- Ship the bash and zsh completion scripts, the systemd unit and the
  environment file.