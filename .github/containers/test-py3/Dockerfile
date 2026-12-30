FROM quay.io/centos/centos:stream10

LABEL org.opencontainers.image.source=https://github.com/beaker-project/beaker

RUN dnf install -y 'dnf-command(config-manager)' \
    && dnf config-manager --set-enabled crb \
    && dnf install -y epel-release \
    && dnf install -y \
        python3 python3-pip \
        python3-sqlalchemy python3-alembic python3-daemon python3-flask \
        python3-lxml python3-configobj \
        python3-ldap python3-netaddr python3-passlib python3-pwquality \
        python3-rpm python3-decorator python3-itsdangerous python3-werkzeug \
        python3-requests python3-requests-kerberos python3-gssapi python3-mysqlclient \
        python3-pytest python3-aiosmtpd python3-gunicorn python3-formencode \
        python3-prettytable python3-jinja2 python3-rdflib python3-gevent \
        mariadb openldap-servers openldap-clients lsof krb5-server nss_wrapper cpio \
        createrepo_c mtools syslinux ipxe-bootimgs-x86 \
        git-core python3-lesscpy python3-rcssmin uglify-js \
        chromium chromedriver liberation-sans-fonts \
    && dnf clean all \
    && python3 -m pip install --no-cache-dir selenium==4.29.0
