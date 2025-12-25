# Use Ubuntu 20.04 LTS, which has a proven-stable Python 3.8 interpreter
FROM ubuntu:20.04

# Avoid interactive prompts during package installation
ENV DEBIAN_FRONTEND=noninteractive

# Install system dependencies for Ubuntu 20.04
RUN apt-get update && apt-get install -y \
    python3.8 \
    python3-pip \
    git \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Set up a working directory
WORKDIR /app

# --- INSTALLATION ---
# Install all Python packages in a SINGLE, ATOMIC command.
RUN pip3 install \
    "setuptools<60" \
    "greenlet==1.1.3" \
    "eventlet==0.30.2" \
    "webob" \
    --no-build-isolation \
    ryu

# --- COPY OUR CUSTOM CODE ---
# Copy our custom controller script into the container's working directory
COPY qos_controller.py .

# --- EXECUTION ---
# The default command to run when the container starts.
# This now runs OUR controller script.
## NAYA CHANGE: Ryu ko bataya ki REST API 8080 port par chalani hai
CMD ["ryu-manager", "--observe-links", "--wsapi-port", "8080", "qos_controller.py"]