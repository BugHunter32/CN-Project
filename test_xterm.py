#!/usr/bin/python3
"""
ULTRA-SIMPLE DEBUG VERSION.
Goal: Just open two xterm windows and keep them open.
"""
import os
import time
from mininet.net import Mininet
from mininet.topo import Topo
from mininet.term import makeTerm
from mininet.log import setLogLevel, info

# Define a simple topology
class SOHOTopo(Topo):
    def build(self):
        h1 = self.addHost('h1')
        h3 = self.addHost('h3')
        s1 = self.addSwitch('s1')
        self.addLink(h1, s1)
        self.addLink(h3, s1)

# Main execution block
if __name__ == '__main__':
    setLogLevel('info')
    net = None

    info("*** Granting X server access to local users...\n")
    os.system('xhost +local:')

    try:
        info("*** Creating network...\n")
        net = Mininet(topo=SOHOTopo())
        net.start()

        info("*** Getting hosts...\n")
        h1 = net.get('h1')
        h3 = net.get('h3')

        info("*** Attempting to open two xterm windows...\n")
        simple_cmd = 'echo "This window is a test. It will stay open for 30 seconds."; sleep 30'
        
        # Open the xterm windows
        net.terms += makeTerm(h1, title='h1 Test Window', cmd=f"bash -c '{simple_cmd}'")
        net.terms += makeTerm(h3, title='h3 Test Window', cmd=f"bash -c '{simple_cmd}'")

        info(">>> Two xterm windows should now be open. <<<")
        info(">>> The script will wait for 30 seconds before cleaning up. <<< \n")
        time.sleep(30)

    except Exception as e:
        info(f"An error occurred: {e}\n")

    finally:
        info("\n*** Cleaning up...\n")
        if net:
            net.stop()
        
        info("*** Revoking X server access...\n")
        os.system('xhost -local:')
        os.system('sudo mn -c > /dev/null 2>&1')
        info("*** Script finished. ***\n")