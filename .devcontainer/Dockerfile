# The dev container's image (docs/technical-details.md#the-dev-container).
# Python 3.12 is what the unit tests' main run uses (emulator-check.yml); the
# digest pins the image, and Dependabot's docker entry moves it.
FROM mcr.microsoft.com/devcontainers/python:3.12-bookworm@sha256:810cf704128b9d4fa64dc14576335655340871e7a2c046bb08f7952549cb92c5

# What the tool and tools/repo call that the image lacks: ip, arp, ping, ps,
# rsync and ssh.
RUN apt-get update \
    && apt-get install -y --no-install-recommends iproute2 iputils-ping net-tools openssh-client procps rsync \
    && rm -rf /var/lib/apt/lists/*

# The image's user (vscode, uid 1000) becomes you, with your home folder at the
# same path as on your computer, so that what points into it - the signing key
# named in ~/.gitconfig, ~/.ssh/config, the folder Claude Code names after the
# project's path - is found here as there. The names come from your computer
# (devcontainer.json's build args), so none is kept in the repository. The
# sudoers file keeps its name: sudo ignores one whose name has a dot, as a user
# name may.
ARG USERNAME
ARG USER_HOME
RUN if [ "$USERNAME" != vscode ]; then \
        usermod --login "$USERNAME" --home "$USER_HOME" --move-home vscode \
        && groupmod --new-name "$USERNAME" vscode \
        && sed -i "s/^vscode /$USERNAME /" /etc/sudoers.d/vscode; \
    fi
