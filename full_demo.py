#!/usr/bin/python3

"""
FINAL POLISHED VERSION: This script runs a full SDN QoS demonstration.
It stages two scenarios: one without QoS and one with a custom Ryu controller
that prioritizes video traffic. It uses a direct xterm launch method that is
confirmed to work on the target system.
"""
import os
import time
import re
from mininet.net import Mininet
from mininet.topo import Topo
from mininet.link import TCLink
from mininet.node import OVSKernelSwitch, RemoteController
from mininet.log import setLogLevel, info

# --- Configuration ---
CONTROLLER_IP = '127.0.0.1'
CONTROLLER_PORT = 6633
CONTROLLER_API_PORT = 8080 
DOCKER_IMAGE_NAME = 'sdn-qos-project'
DEMO_CONTAINER_NAME = 'sdn-qos-demo-controller'
DEMO_DURATION = 20
CONGESTION_START_DELAY = 10
API_RULE_DELAY = 15

class SOHOTopo(Topo):
    """A simple topology of a server (h1) and two clients (h3, h4) connected to a single switch."""
    def build(self):
        h1 = self.addHost('h1', ip='10.0.0.1/24', privateDirs=[('/media', './')])
        h3 = self.addHost('h3', ip='10.0.0.3/24')
        h4 = self.addHost('h4', ip='10.0.0.4/24')
        s1 = self.addSwitch('s1')
        self.addLink(h1, s1)
        self.addLink(h3, s1)
        self.addLink(h4, s1)

def configure_queues_and_limits(switch_name='s1'):
    """Configures OVS queues on the server's switch port to create a bottleneck."""
    info(f"*** Configuring 3 Mbps bottleneck with QoS queues on {switch_name}-eth1\n")
    port_name = f'{switch_name}-eth1'
    os.system(f'ovs-vsctl --if-exists clear Port {port_name} qos')
    os.system(f'ovs-vsctl set port {port_name} qos=@qos_profile -- '
              f'--id=@qos_profile create qos type=linux-htb other-config:max-rate=3000000 '
              f'queues:0=@hpq queues:1=@lpq -- '
              f'--id=@hpq create queue other-config:min-rate=2000000 -- '
              f'--id=@lpq create queue other-config:max-rate=1000000')

def parse_iperf_log(log_file):
    """Parses the iperf output file to extract final summary statistics."""
    results = {'tcp_bw': 'N/A', 'udp_bw': 'N/A', 'udp_jitter': 'N/A', 'udp_loss': 'N/A'}
    info(f"--- Parsing log file: {log_file} ---\n")
    try:
        with open(log_file, 'r') as f:
            log_content = f.read()
            # Regex is designed to find the final summary line for a 20-second test
            tcp_regex = r'\[\s*\d+\]\s+0\.0.*-.*20\..*sec\s+.*\s+(\d+\.?\d*\s+[KM]bits/sec)'
            udp_regex = r'\[\s*\d+\]\s+0\.0.*-.*20\..*sec\s+.*\s+(\d+\.?\d*\s+[KM]bits/sec)\s+(\d+\.?\d*\s+ms)\s+\d+/(\d+)\s+\((\d+%)'
            
            tcp_matches = re.findall(tcp_regex, log_content)
            if tcp_matches: results['tcp_bw'] = tcp_matches[-1]
            
            udp_matches = re.findall(udp_regex, log_content)
            if udp_matches:
                udp_summary = udp_matches[-1]
                if len(udp_summary) == 4:
                    results['udp_bw'], results['udp_jitter'], results['udp_loss'] = udp_summary[0], udp_summary[1], udp_summary[3]
    except FileNotFoundError: 
        info(f"Log file {log_file} not found.\n")
    return results


def run_test(controller_command, log_file, with_qos=False):
    """A single, unified function to run a test scenario."""
    net = None
    if os.path.exists(log_file): os.remove(log_file)
    
    try:
        info(f"*** Starting Controller for this test...\n")
        if with_qos: # Add API port mapping only for the QoS controller
            controller_command = controller_command.replace(f"-p {CONTROLLER_PORT}:{CONTROLLER_PORT}", f"-p {CONTROLLER_PORT}:{CONTROLLER_PORT} -p {CONTROLLER_API_PORT}:{CONTROLLER_API_PORT}")
        os.system(controller_command)
        time.sleep(5)

        net = Mininet(topo=SOHOTopo(), switch=OVSKernelSwitch, controller=RemoteController('c0', ip=CONTROLLER_IP, port=CONTROLLER_PORT), link=TCLink, autoSetMacs=True)
        net.start()
        time.sleep(2)
        configure_queues_and_limits('s1')

        h1, h3, h4 = net.get('h1', 'h3', 'h4')

        info("*** Starting iperf servers and VLC stream...\n")
        h1.cmd(f'iperf -s -u -i 1 > {log_file} &')
        h1.cmd(f'iperf -s -p 5002 >> {log_file} &')
        
        USERNAME = os.environ.get('SUDO_USER', os.getlogin())
        h1.cmd(f'xterm -T "h1: VLC Server ({log_file})" -e "su {USERNAME} -c \\"vlc -I dummy /media/sample.mp4 --sout \'#udp{{dst=10.0.0.3:1234}}\' --loop\\"" &')
        h3.cmd(f'xterm -T "h3: VLC Client ({log_file})" -e "su {USERNAME} -c \\"vlc udp://@:1234\\"" &')

        info(f"*** Video stream is running. Congestion will start in {CONGESTION_START_DELAY}s.\n")
        time.sleep(CONGESTION_START_DELAY)

        info("*** Starting iperf clients to create congestion...\n")
        h3.cmd(f'iperf -c 10.0.0.1 -u -b 1.5M -t {DEMO_DURATION} >> {log_file} &')
        h4.cmd(f'iperf -c 10.0.0.1 -p 5002 -t {DEMO_DURATION} >> {log_file} &')
        
        if with_qos:
            api_delay = API_RULE_DELAY - CONGESTION_START_DELAY
            info(f"*** API call will be made in {api_delay} seconds...\n")
            time.sleep(api_delay)
            info(f"*** Making API call to prioritize TCP traffic from h4 (10.0.0.4)!\n")
            api_cmd = (f"curl -X POST -d '{{\"ip\": \"10.0.0.4\", \"queue_id\": 0}}' "
                       f"http://{CONTROLLER_IP}:{CONTROLLER_API_PORT}/qos/rules")
            os.system(api_cmd)
        
        info(f"*** Test running for {DEMO_DURATION} seconds. Please observe the VLC client window.***\n")
        time.sleep(DEMO_DURATION + 3)

    finally:
        info(f"\n*** Test for '{log_file}' finished. Cleaning up...\n")
        os.system("killall -q xterm iperf vlc")
        if net: net.stop()
        os.system(f"docker stop {DEMO_CONTAINER_NAME} > /dev/null 2>&1")
        time.sleep(2)

    # --- Print Summary ---
    results = parse_iperf_log(log_file)
    info("-" * 60)
    info(f"SUMMARY FOR: {log_file}")
    info("-" * 60)
    info(f"  - Real-time (UDP Video) Bandwidth : {results['udp_bw']}")
    info(f"  - Real-time (UDP Video) Jitter    : {results['udp_jitter']}")
    info(f"  - Real-time (UDP Video) Packet Loss: {results['udp_loss']}")
    info(f"  - Bulk (TCP File) Bandwidth      : {results['tcp_bw']}")
    info("-" * 60 + "\n")

if __name__ == '__main__':
    setLogLevel('info')
    
    info("*** Performing pre-demo cleanup...\n")
    os.system('sudo mn -c > /dev/null 2>&1')
    os.system(f"docker rm -f {DEMO_CONTAINER_NAME} > /dev/null 2>&1")
    time.sleep(2)
    info("*** Building Docker image for the controller...\n")
    os.system(f"docker build -t {DOCKER_IMAGE_NAME} . > /dev/null")

    # --- Test 1: Without QoS ---
    info("="*60 + "\n= Running Test 1: WITHOUT QoS (Simple L2 Switch) =\n" + "="*60)
    dumb_controller_cmd = (f"docker run --rm --name {DEMO_CONTAINER_NAME} -d -p {CONTROLLER_PORT}:{CONTROLLER_PORT} "
                           f"{DOCKER_IMAGE_NAME} ryu-manager ryu.app.simple_switch_13")
    run_test(dumb_controller_cmd, "without_qos.log", with_qos=False)

    input(">>> Press Enter to proceed to the WITH QoS test... <<<\n")

    # --- Test 2: With QoS ---
    info("="*60 + "\n= Running Test 2: WITH QoS (Custom Controller) =\n" + "="*60)
    qos_controller_cmd = (f"docker run --rm --name {DEMO_CONTAINER_NAME} -d -p {CONTROLLER_PORT}:{CONTROLLER_PORT} "
                          f"{DOCKER_IMAGE_NAME}")
    run_test(qos_controller_cmd, "with_qos.log", with_qos=True)

    info("\n*** Demo Complete. You can now examine 'without_qos.log' and 'with_qos.log'. ***\n")