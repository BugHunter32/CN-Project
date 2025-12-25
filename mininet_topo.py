# mininet_qos.py

import os
import time
from mininet.net import Mininet
from mininet.topo import Topo
from mininet.link import TCLink
from mininet.node import OVSKernelSwitch, RemoteController
from mininet.cli import CLI
from mininet.log import setLogLevel, info

class SOHOTopo(Topo):
    "Simple SOHO topology with a bottleneck."
    def build(self):
        h1 = self.addHost('h1', ip='10.0.0.1/24')
        h2 = self.addHost('h2', ip='10.0.0.2/24')
        h3 = self.addHost('h3', ip='10.0.0.3/24') 
        h4 = self.addHost('h4', ip='10.0.0.4/24')

        s1 = self.addSwitch('s1')

        self.addLink(h1, s1)
        self.addLink(h2, s1)
        
        self.addLink(h3, s1, cls=TCLink, bw=10) 
        self.addLink(h4, s1, cls=TCLink, bw=10) 

def configure_queues(switch_name='s1'):
    """Configure priority queues on the switch interface s1-eth3."""
    info(f"*** Configuring QoS queues on {switch_name}\n")
    port_name = f'{switch_name}-eth3' 
    os.system(f'ovs-vsctl -- destroy QoS {port_name} -- clear Port {port_name} qos')

    cmd = (f'ovs-vsctl set port {port_name} qos=@qos_profile -- '
           f'--id=@qos_profile create qos type=linux-htb '
           f'other-config:max-rate=3000000 '
           f'queues:0=@high_prio_q queues:1=@low_prio_q -- '
           f'--id=@high_prio_q create queue other-config:min-rate=1000000 other-config:max-rate=1500000 -- '
           f'--id=@low_prio_q create queue other-config:max-rate=500000')
    
    os.system(cmd)
    info(f"*** Queues configured on {port_name}.\n")

def run():
    "Create and run the network."
    # Connect to Ryu controller
    controller = RemoteController('c0', ip='127.0.0.1', port=6633)
    
    net = Mininet(
        topo=SOHOTopo(),
        switch=OVSKernelSwitch,
        controller=controller,
        link=TCLink,
        autoSetMacs=True
    )

    info("*** Starting network\n")
    net.start()

    info("*** Waiting for controller to come up and switch to initialize...\n")
    time.sleep(3)
    
    configure_queues('s1')

    info("*** Network is ready. Starting CLI.\n")
    CLI(net)

    info("*** Stopping network\n")
    net.stop()

if __name__ == '__main__':
    setLogLevel('info')
    run()