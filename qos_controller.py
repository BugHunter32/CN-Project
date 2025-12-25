
import json
from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, ipv4, udp, tcp
from ryu.app.wsgi import ControllerBase, WSGIApplication, route
from webob import Response

class QoSController(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]
    _CONTEXTS = {'wsgi': WSGIApplication}

    def __init__(self, *args, **kwargs):
        super(QoSController, self).__init__(*args, **kwargs)
        self.mac_to_port = {}
        self.qos_rules = {}
        
        wsgi = kwargs['wsgi']
        wsgi.register(QoSApiController, {'qos_controller_app': self})
        
        self.logger.info("SDN QoS Controller with REST API Initialized")

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        """Install a low-priority table-miss flow entry to send all unknown packets to the controller."""
        datapath = ev.msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(ofproto.OFPP_CONTROLLER, ofproto.OFPCML_NO_BUFFER)]
        self.add_flow(datapath, 0, match, actions)
        self.logger.info("Installed table-miss flow entry for switch %d", datapath.id)

    def add_flow(self, datapath, priority, match, actions):
        """Helper method to add a flow entry to a switch."""
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
        mod = parser.OFPFlowMod(datapath=datapath, priority=priority, match=match, instructions=inst, idle_timeout=15, hard_timeout=30)
        datapath.send_msg(mod)

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def _packet_in_handler(self, ev):
        """Handle incoming packets, learn MACs, and install QoS flow rules."""
        msg = ev.msg
        datapath = msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        in_port = msg.match['in_port']

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocol(ethernet.ethernet)
        dpid = datapath.id
        self.mac_to_port.setdefault(dpid, {})

        self.mac_to_port[dpid][eth.src] = in_port

        if eth.dst in self.mac_to_port[dpid]:
            out_port = self.mac_to_port[dpid][eth.dst]
        else:
            out_port = ofproto.OFPP_FLOOD

        actions = [parser.OFPActionOutput(out_port)]

        if out_port != ofproto.OFPP_FLOOD:
            ip_pkt = pkt.get_protocol(ipv4.ipv4)
            if ip_pkt:
                src_ip = ip_pkt.src
                dst_ip = ip_pkt.dst
                queue_id = None
                match = None
                
                if src_ip in self.qos_rules:
                    queue_id = self.qos_rules[src_ip]
                    match = parser.OFPMatch(eth_type=0x0800, ipv4_src=src_ip)
                    self.logger.info(f"API RULE: Prioritizing traffic from {src_ip} to Queue {queue_id}")
                
                if not match:
                    udp_pkt = pkt.get_protocol(udp.udp)
                    tcp_pkt = pkt.get_protocol(tcp.tcp)
                    if udp_pkt:
                        queue_id = 0  # High priority queue for UDP
                        match = parser.OFPMatch(eth_type=0x0800, ip_proto=17, ipv4_src=src_ip, ipv4_dst=dst_ip, udp_src=udp_pkt.src_port, udp_dst=udp_pkt.dst_port)
                    elif tcp_pkt:
                        queue_id = 1  # Low priority queue for TCP
                        match = parser.OFPMatch(eth_type=0x0800, ip_proto=6, ipv4_src=src_ip, ipv4_dst=dst_ip, tcp_src=tcp_pkt.src_port, tcp_dst=tcp_pkt.dst_port)
                
                if match and queue_id is not None:
                    qos_actions = [parser.OFPActionSetQueue(queue_id), parser.OFPActionOutput(out_port)]
                    priority = 20 if src_ip in self.qos_rules else 10 # API rules get higher priority
                    self.add_flow(datapath, priority, match, qos_actions)
                    self.logger.info(f"Installed QoS rule on Switch {dpid} for {src_ip}->{dst_ip} -> Queue {queue_id}")

        packet_out_data = msg.data if msg.buffer_id == ofproto.OFP_NO_BUFFER else None
        out = parser.OFPPacketOut(datapath=datapath, buffer_id=msg.buffer_id, in_port=in_port, actions=actions, data=packet_out_data)
        datapath.send_msg(out)

class QoSApiController(ControllerBase):
    """A simple REST API to dynamically add QoS rules."""
    def __init__(self, req, link, data, **config):
        super(QoSApiController, self).__init__(req, link, data, **config)
        self.qos_app = data['qos_controller_app']

    @route('qos', '/qos/rules', methods=['POST'])
    def set_qos_rule(self, req, **kwargs):
        try:
            body = req.json
            ip = body.get('ip')
            queue_id = int(body.get('queue_id'))
            if not ip or queue_id not in [0, 1]:
                return Response(status=400, body="Error: JSON body must contain 'ip' and 'queue_id' (0 or 1).\n")
            
            self.qos_app.qos_rules[ip] = queue_id
            self.qos_app.logger.info(f"API: Added/Updated QoS rule: IP {ip} -> Queue {queue_id}")
            return Response(status=200, body=f"Rule created for IP {ip} -> Queue {queue_id}.\n")
        except Exception as e:
            return Response(status=500, body=str(e))

    @route('qos', '/qos/rules', methods=['GET'])
    def get_qos_rules(self, req, **kwargs):
        body = json.dumps(self.qos_app.qos_rules)
        return Response(content_type='application/json', body=body)