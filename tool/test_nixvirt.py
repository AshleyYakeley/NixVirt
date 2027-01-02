import unittest
import uuid
from unittest import mock

import libvirt
import nixvirt


NET_UUID = "70b08691-28dc-4b47-90a1-45bbeac9ab5a"
NET_UUID_BYTES = uuid.UUID(NET_UUID).bytes


def make_network_xml(ip_blocks, name="default", bridge="virbr0", mtu=None, dns="", connections=None):
    conn_attr = f" connections='{connections}'" if connections is not None else ""
    mtu_xml = f"  <mtu size='{mtu}'/>\n" if mtu is not None else ""
    ips_xml = "\n".join(ip_blocks)
    return (
        f"<network{conn_attr}>\n"
        f"  <name>{name}</name>\n"
        f"  <uuid>{NET_UUID}</uuid>\n"
        f"  <bridge name='{bridge}' stp='on' delay='0'/>\n"
        f"{mtu_xml}"
        f"{dns}"
        f"{ips_xml}\n"
        "</network>\n"
    )


def make_ipv4_block(address="192.168.122.1", netmask="255.255.255.0", hosts=None, include_range=True):
    range_xml = "      <range start='192.168.122.2' end='192.168.122.254'/>\n" if include_range else ""
    hosts_xml = "".join(f"      {h}\n" for h in (hosts or []))
    dhcp_xml = ""
    if range_xml or hosts_xml:
        dhcp_xml = f"    <dhcp>\n{range_xml}{hosts_xml}    </dhcp>\n"
    return (
        f"  <ip address='{address}' netmask='{netmask}'>\n"
        f"{dhcp_xml}"
        "  </ip>"
    )


def make_ipv6_block(address="fd00:122::1", prefix="64", hosts=None, include_range=True):
    range_xml = "      <range start='fd00:122::2' end='fd00:122::ff'/>\n" if include_range else ""
    hosts_xml = "".join(f"      {h}\n" for h in (hosts or []))
    dhcp_xml = ""
    if range_xml or hosts_xml:
        dhcp_xml = f"    <dhcp>\n{range_xml}{hosts_xml}    </dhcp>\n"
    return (
        f"  <ip family='ipv6' address='{address}' prefix='{prefix}'>\n"
        f"{dhcp_xml}"
        "  </ip>"
    )


def make_mock_session(verbose=False):
    session = mock.MagicMock()
    session.driver = "QEMU"
    session.verbose = verbose
    session.conn = mock.MagicMock()
    session.vreport = mock.MagicMock()
    return session


def make_mock_lvnet(inactive_xml, live_xml=None, active=True):
    lvnet = mock.MagicMock()
    lvnet.UUID.return_value = NET_UUID_BYTES
    lvnet.isActive.return_value = active
    live = inactive_xml if live_xml is None else live_xml

    def xml_desc(flags=0):
        if flags & libvirt.VIR_NETWORK_XML_INACTIVE:
            return inactive_xml
        return live

    lvnet.XMLDesc.side_effect = xml_desc
    return lvnet


class TestNetworkLiveUpdate(unittest.TestCase):
    def test_add_delete_modify_ipv4_hosts(self):
        session = make_mock_session()
        nc = nixvirt.NetworkConnection(session)
        host_keep = "<host mac='52:54:00:00:00:01' name='vm1' ip='192.168.122.10'/>"
        host_old = "<host mac='52:54:00:00:00:02' name='vm2' ip='192.168.122.20'/>"
        host_mod = "<host mac='52:54:00:00:00:02' name='vm2' ip='192.168.122.21'/>"
        host_new = "<host mac='52:54:00:00:00:03' name='vm3' ip='192.168.122.30'/>"

        live_xml = make_network_xml([make_ipv4_block(hosts=[host_keep, host_old])], connections=2)
        new_xml = make_network_xml([make_ipv4_block(hosts=[host_keep, host_mod, host_new])])

        lvnet = make_mock_lvnet(new_xml, live_xml=live_xml, active=True)
        vobj = nixvirt.VObject(nc, lvnet)

        result = nc._tryLiveUpdate(vobj, nixvirt.xmlToETree(new_xml))
        self.assertTrue(result)

        # Verify DELETE happens before ADD_LAST with parentIndex=0 and AFFECT_LIVE
        self.assertEqual(lvnet.update.call_count, 3)
        calls = lvnet.update.call_args_list
        self.assertEqual(
            calls[0].args,
            (
                libvirt.VIR_NETWORK_UPDATE_COMMAND_DELETE,
                libvirt.VIR_NETWORK_SECTION_IP_DHCP_HOST,
                0,
                '<host mac="52:54:00:00:00:02" name="vm2" ip="192.168.122.20"/>',
                libvirt.VIR_NETWORK_UPDATE_AFFECT_LIVE,
            ),
        )
        self.assertEqual(
            calls[1].args,
            (
                libvirt.VIR_NETWORK_UPDATE_COMMAND_ADD_LAST,
                libvirt.VIR_NETWORK_SECTION_IP_DHCP_HOST,
                0,
                '<host mac="52:54:00:00:00:02" name="vm2" ip="192.168.122.21"/>',
                libvirt.VIR_NETWORK_UPDATE_AFFECT_LIVE,
            ),
        )
        self.assertEqual(
            calls[2].args,
            (
                libvirt.VIR_NETWORK_UPDATE_COMMAND_ADD_LAST,
                libvirt.VIR_NETWORK_SECTION_IP_DHCP_HOST,
                0,
                '<host mac="52:54:00:00:00:03" name="vm3" ip="192.168.122.30"/>',
                libvirt.VIR_NETWORK_UPDATE_AFFECT_LIVE,
            ),
        )

    def test_dual_stack_ipv4_and_ipv6_parent_index(self):
        session = make_mock_session()
        nc = nixvirt.NetworkConnection(session)

        v4_old = "<host mac='52:54:00:aa:00:01' name='v4-old' ip='192.168.122.10'/>"
        v4_new = "<host mac='52:54:00:aa:00:02' name='v4-new' ip='192.168.122.11'/>"
        v6_old = "<host id='0:3:0:1:52:54:0:aa:0:1' name='v6-old' ip='fd00:122::10'/>"
        v6_new = "<host id='0:3:0:1:52:54:0:aa:0:2' name='v6-new' ip='fd00:122::11'/>"

        live_xml = make_network_xml([
            make_ipv4_block(hosts=[v4_old]),
            make_ipv6_block(hosts=[v6_old]),
        ], connections=1)
        new_xml = make_network_xml([
            make_ipv4_block(hosts=[v4_new]),
            make_ipv6_block(hosts=[v6_new]),
        ])

        lvnet = make_mock_lvnet(new_xml, live_xml=live_xml, active=True)
        vobj = nixvirt.VObject(nc, lvnet)

        self.assertTrue(nc._tryLiveUpdate(vobj, nixvirt.xmlToETree(new_xml)))

        self.assertEqual(lvnet.update.call_count, 4)
        calls = lvnet.update.call_args_list
        # Deletes first: ip[0] then ip[1]
        self.assertEqual(calls[0].args[0], libvirt.VIR_NETWORK_UPDATE_COMMAND_DELETE)
        self.assertEqual(calls[0].args[2], 0)
        self.assertIn("192.168.122.10", calls[0].args[3])

        self.assertEqual(calls[1].args[0], libvirt.VIR_NETWORK_UPDATE_COMMAND_DELETE)
        self.assertEqual(calls[1].args[2], 1)
        self.assertIn("fd00:122::10", calls[1].args[3])

        # Adds second: ip[0] then ip[1]
        self.assertEqual(calls[2].args[0], libvirt.VIR_NETWORK_UPDATE_COMMAND_ADD_LAST)
        self.assertEqual(calls[2].args[2], 0)
        self.assertIn("192.168.122.11", calls[2].args[3])

        self.assertEqual(calls[3].args[0], libvirt.VIR_NETWORK_UPDATE_COMMAND_ADD_LAST)
        self.assertEqual(calls[3].args[2], 1)
        self.assertIn("fd00:122::11", calls[3].args[3])

    def test_ipv6_only_change_targets_parent_index_1(self):
        session = make_mock_session()
        nc = nixvirt.NetworkConnection(session)

        v4_host = "<host mac='52:54:00:aa:00:01' name='v4' ip='192.168.122.10'/>"
        v6_host = "<host id='0:3:0:1:52:54:0:aa:0:1' name='v6' ip='fd00:122::10'/>"

        live_xml = make_network_xml([
            make_ipv4_block(hosts=[v4_host]),
            make_ipv6_block(hosts=[]),
        ])
        new_xml = make_network_xml([
            make_ipv4_block(hosts=[v4_host]),
            make_ipv6_block(hosts=[v6_host]),
        ])

        lvnet = make_mock_lvnet(new_xml, live_xml=live_xml, active=True)
        vobj = nixvirt.VObject(nc, lvnet)

        self.assertTrue(nc._tryLiveUpdate(vobj, nixvirt.xmlToETree(new_xml)))
        lvnet.update.assert_called_once_with(
            libvirt.VIR_NETWORK_UPDATE_COMMAND_ADD_LAST,
            libvirt.VIR_NETWORK_SECTION_IP_DHCP_HOST,
            1,
            '<host id="0:3:0:1:52:54:0:aa:0:1" name="v6" ip="fd00:122::10"/>',
            libvirt.VIR_NETWORK_UPDATE_AFFECT_LIVE,
        )

    def test_host_with_lease_child_and_no_dhcp_range(self):
        session = make_mock_session()
        nc = nixvirt.NetworkConnection(session)

        live_xml = make_network_xml([
            make_ipv4_block(hosts=[], include_range=False),
        ])
        new_xml = make_network_xml([
            make_ipv4_block(
                hosts=["<host mac='52:54:00:aa:00:01' name='vm1' ip='192.168.122.10'><lease expiry='24' unit='hours'/></host>"],
                include_range=False,
            ),
        ])

        lvnet = make_mock_lvnet(new_xml, live_xml=live_xml, active=True)
        vobj = nixvirt.VObject(nc, lvnet)

        self.assertTrue(nc._tryLiveUpdate(vobj, nixvirt.xmlToETree(new_xml)))
        lvnet.update.assert_called_once()
        args = lvnet.update.call_args.args
        self.assertEqual(args[0], libvirt.VIR_NETWORK_UPDATE_COMMAND_ADD_LAST)
        self.assertEqual(args[2], 0)
        self.assertIn("<lease", args[3])

    def test_host_attribute_order_only_makes_no_update_calls(self):
        session = make_mock_session()
        nc = nixvirt.NetworkConnection(session)

        live_xml = make_network_xml([
            make_ipv4_block(hosts=["<host mac='52:54:00:00:00:01' name='vm1' ip='192.168.122.10'/>"])
        ], connections=3)
        new_xml = make_network_xml([
            make_ipv4_block(hosts=["<host ip='192.168.122.10' mac='52:54:00:00:00:01' name='vm1'/>"])
        ])

        lvnet = make_mock_lvnet(new_xml, live_xml=live_xml, active=True)
        vobj = nixvirt.VObject(nc, lvnet)

        self.assertTrue(nc._tryLiveUpdate(vobj, nixvirt.xmlToETree(new_xml)))
        lvnet.update.assert_not_called()

    def test_live_runtime_connections_attrs_on_forward_elements_ignored(self):
        session = make_mock_session()
        nc = nixvirt.NetworkConnection(session)

        live_xml = (
            "<network connections='2'>\n"
            "  <name>default</name>\n"
            f"  <uuid>{NET_UUID}</uuid>\n"
            "  <forward mode='nat'>\n"
            "    <interface dev='eth0' connections='2'/>\n"
            "  </forward>\n"
            "  <bridge name='virbr0' stp='on' delay='0'/>\n"
            "  <ip address='192.168.122.1' netmask='255.255.255.0'>\n"
            "    <dhcp>\n"
            "      <range start='192.168.122.2' end='192.168.122.254'/>\n"
            "    </dhcp>\n"
            "  </ip>\n"
            "</network>\n"
        )
        new_xml = (
            "<network>\n"
            "  <name>default</name>\n"
            f"  <uuid>{NET_UUID}</uuid>\n"
            "  <forward mode='nat'>\n"
            "    <interface dev='eth0'/>\n"
            "  </forward>\n"
            "  <bridge name='virbr0' stp='on' delay='0'/>\n"
            "  <ip address='192.168.122.1' netmask='255.255.255.0'>\n"
            "    <dhcp>\n"
            "      <range start='192.168.122.2' end='192.168.122.254'/>\n"
            "      <host mac='52:54:00:00:00:01' name='vm1' ip='192.168.122.10'/>\n"
            "    </dhcp>\n"
            "  </ip>\n"
            "</network>\n"
        )

        lvnet = make_mock_lvnet(new_xml, live_xml=live_xml, active=True)
        vobj = nixvirt.VObject(nc, lvnet)

        self.assertTrue(nc._tryLiveUpdate(vobj, nixvirt.xmlToETree(new_xml)))
        lvnet.update.assert_called_once()

    def test_non_dhcp_changes_fall_back_to_restart(self):
        session = make_mock_session()
        nc = nixvirt.NetworkConnection(session)

        base_host = "<host mac='52:54:00:00:00:01' name='vm1' ip='192.168.122.10'/>"
        live_xml = make_network_xml([make_ipv4_block(hosts=[base_host]), make_ipv6_block()], connections=1)

        cases = [
            # IPv4 address changed
            make_network_xml([make_ipv4_block(address="192.168.123.1", hosts=[base_host]), make_ipv6_block()]),
            # IPv4 netmask changed
            make_network_xml([make_ipv4_block(netmask="255.255.0.0", hosts=[base_host]), make_ipv6_block()]),
            # IPv6 prefix changed
            make_network_xml([make_ipv4_block(hosts=[base_host]), make_ipv6_block(prefix="48")]),
            # DHCP range removed
            make_network_xml([make_ipv4_block(hosts=[base_host], include_range=False), make_ipv6_block()]),
            # Bridge name changed
            make_network_xml([make_ipv4_block(hosts=[base_host]), make_ipv6_block()], bridge="virbr1"),
            # MTU added
            make_network_xml([make_ipv4_block(hosts=[base_host]), make_ipv6_block()], mtu=9000),
            # DNS host changed (must not be confused with DHCP host)
            make_network_xml(
                [make_ipv4_block(hosts=[base_host]), make_ipv6_block()],
                dns="  <dns><host ip='192.168.122.10'><hostname>vm1</hostname></host></dns>\n",
            ),
            # IP blocks reordered
            make_network_xml([make_ipv6_block(), make_ipv4_block(hosts=[base_host])]),
            # Combined DHCP host + MTU change
            make_network_xml(
                [make_ipv4_block(hosts=["<host mac='52:54:00:00:00:02' name='vm2' ip='192.168.122.20'/>"]), make_ipv6_block()],
                mtu=1500,
            ),
        ]

        for idx, changed_xml in enumerate(cases):
            with self.subTest(case=idx):
                lvnet = make_mock_lvnet(changed_xml, live_xml=live_xml, active=True)
                vobj = nixvirt.VObject(nc, lvnet)
                self.assertFalse(nc._tryLiveUpdate(vobj, nixvirt.xmlToETree(changed_xml)))
                lvnet.update.assert_not_called()

    def test_diverged_live_and_persistent_dhcp_hosts_syncs_all_missing_hosts(self):
        """Live has A; persistent had A+B (from restart=false); new persistent has A+B+C.
        Live update must add both B and C so live and persistent match."""
        session = make_mock_session(verbose=True)
        nc = nixvirt.NetworkConnection(session)

        host_a = "<host mac='52:54:00:00:00:01' name='a' ip='192.168.122.10'/>"
        host_b = "<host mac='52:54:00:00:00:02' name='b' ip='192.168.122.11'/>"
        host_c = "<host mac='52:54:00:00:00:03' name='c' ip='192.168.122.12'/>"

        live_xml = make_network_xml([make_ipv4_block(hosts=[host_a])], connections=2)
        old_persistent_xml = make_network_xml([make_ipv4_block(hosts=[host_a, host_b])])
        new_persistent_xml = make_network_xml([make_ipv4_block(hosts=[host_a, host_b, host_c])])

        old_lvnet = make_mock_lvnet(old_persistent_xml, live_xml=live_xml, active=True)
        new_lvnet = make_mock_lvnet(new_persistent_xml, live_xml=live_xml, active=True)
        session.conn.networkLookupByUUID.return_value = old_lvnet
        session.conn.networkDefineXML.return_value = new_lvnet
        session.conn.listAllDomains.return_value = []

        spec = nixvirt.ObjectSpec.fromDefinition(nc, new_persistent_xml, active=True, restart=None)
        spec.define()

        self.assertEqual(new_lvnet.update.call_count, 2)
        self.assertEqual(
            new_lvnet.update.call_args_list[0].args,
            (
                libvirt.VIR_NETWORK_UPDATE_COMMAND_ADD_LAST,
                libvirt.VIR_NETWORK_SECTION_IP_DHCP_HOST,
                0,
                '<host mac="52:54:00:00:00:02" name="b" ip="192.168.122.11"/>',
                libvirt.VIR_NETWORK_UPDATE_AFFECT_LIVE,
            ),
        )
        self.assertEqual(
            new_lvnet.update.call_args_list[1].args,
            (
                libvirt.VIR_NETWORK_UPDATE_COMMAND_ADD_LAST,
                libvirt.VIR_NETWORK_SECTION_IP_DHCP_HOST,
                0,
                '<host mac="52:54:00:00:00:03" name="c" ip="192.168.122.12"/>',
                libvirt.VIR_NETWORK_UPDATE_AFFECT_LIVE,
            ),
        )
        old_lvnet.destroy.assert_not_called()

    def test_diverged_live_and_persistent_non_dhcp_change_forces_restart(self):
        """Live has mtu=1500; persistent already has mtu=9000 (from restart=false);
        new persistent keeps mtu=9000 and adds a DHCP host.
        Must fall back to restart so mtu=9000 takes effect on the live network."""
        session = make_mock_session()
        nc = nixvirt.NetworkConnection(session)

        host_a = "<host mac='52:54:00:00:00:01' name='a' ip='192.168.122.10'/>"
        host_b = "<host mac='52:54:00:00:00:02' name='b' ip='192.168.122.11'/>"

        live_xml = make_network_xml([make_ipv4_block(hosts=[host_a])], mtu=1500, connections=1)
        old_persistent_xml = make_network_xml([make_ipv4_block(hosts=[host_a])], mtu=9000)
        new_persistent_xml = make_network_xml([make_ipv4_block(hosts=[host_a, host_b])], mtu=9000)

        old_lvnet = make_mock_lvnet(old_persistent_xml, live_xml=live_xml, active=True)
        new_lvnet = make_mock_lvnet(new_persistent_xml, live_xml=live_xml, active=True)
        session.conn.networkLookupByUUID.return_value = old_lvnet
        session.conn.networkDefineXML.return_value = new_lvnet
        session.conn.listAllDomains.return_value = []

        spec = nixvirt.ObjectSpec.fromDefinition(nc, new_persistent_xml, active=True, restart=None)
        spec.define()

        new_lvnet.update.assert_not_called()
        old_lvnet.destroy.assert_called_once()

    def test_libvirt_error_falls_back_cleanly(self):
        session = make_mock_session(verbose=True)
        nc = nixvirt.NetworkConnection(session)

        live_xml = make_network_xml([make_ipv4_block(hosts=[])])
        new_xml = make_network_xml([
            make_ipv4_block(hosts=["<host mac='52:54:00:00:00:01' name='vm1' ip='192.168.122.10'/>"])
        ])

        lvnet = make_mock_lvnet(new_xml, live_xml=live_xml, active=True)
        lvnet.update.side_effect = libvirt.libvirtError("simulated libvirt error")
        vobj = nixvirt.VObject(nc, lvnet)

        self.assertFalse(nc._tryLiveUpdate(vobj, nixvirt.xmlToETree(new_xml)))
        lvnet.update.assert_called_once()
        self.assertTrue(
            any("live update failed" in call.args[0] for call in session.vreport.call_args_list)
        )

    def test_object_spec_define_live_updates_without_destroying_network_or_vms(self):
        session = make_mock_session(verbose=True)
        nc = nixvirt.NetworkConnection(session)

        old_xml = make_network_xml([
            make_ipv4_block(hosts=["<host mac='52:54:00:00:00:01' name='vm1' ip='192.168.122.10'/>"])
        ])
        live_xml = make_network_xml([
            make_ipv4_block(hosts=["<host mac='52:54:00:00:00:01' name='vm1' ip='192.168.122.10'/>"])
        ], connections=1)
        new_xml = make_network_xml([
            make_ipv4_block(hosts=[
                "<host mac='52:54:00:00:00:01' name='vm1' ip='192.168.122.10'/>",
                "<host mac='52:54:00:00:00:02' name='vm2' ip='192.168.122.20'/>",
            ])
        ])

        old_lvnet = make_mock_lvnet(old_xml, live_xml=live_xml, active=True)
        new_lvnet = make_mock_lvnet(new_xml, live_xml=live_xml, active=True)
        session.conn.networkLookupByUUID.return_value = old_lvnet
        session.conn.networkDefineXML.return_value = new_lvnet

        vm = mock.MagicMock()
        vm.isActive.return_value = True
        session.conn.listAllDomains.return_value = [vm]

        spec = nixvirt.ObjectSpec.fromDefinition(nc, new_xml, active=True, restart=None)
        spec.define()

        new_lvnet.update.assert_called_once_with(
            libvirt.VIR_NETWORK_UPDATE_COMMAND_ADD_LAST,
            libvirt.VIR_NETWORK_SECTION_IP_DHCP_HOST,
            0,
            '<host mac="52:54:00:00:00:02" name="vm2" ip="192.168.122.20"/>',
            libvirt.VIR_NETWORK_UPDATE_AFFECT_LIVE,
        )
        old_lvnet.destroy.assert_not_called()
        new_lvnet.destroy.assert_not_called()
        vm.destroy.assert_not_called()

    def test_object_spec_define_falls_back_to_deactivate_on_non_dhcp_change(self):
        session = make_mock_session()
        nc = nixvirt.NetworkConnection(session)

        old_xml = make_network_xml([make_ipv4_block()], mtu=1500)
        new_xml = make_network_xml([make_ipv4_block()], mtu=9000)

        old_lvnet = make_mock_lvnet(old_xml, live_xml=old_xml, active=True)
        new_lvnet = make_mock_lvnet(new_xml, live_xml=old_xml, active=True)
        session.conn.networkLookupByUUID.return_value = old_lvnet
        session.conn.networkDefineXML.return_value = new_lvnet
        session.conn.listAllDomains.return_value = []

        spec = nixvirt.ObjectSpec.fromDefinition(nc, new_xml, active=True, restart=None)
        spec.define()

        new_lvnet.update.assert_not_called()
        old_lvnet.destroy.assert_called_once()

    def test_object_spec_define_falls_back_on_libvirt_error(self):
        session = make_mock_session(verbose=True)
        nc = nixvirt.NetworkConnection(session)

        old_xml = make_network_xml([make_ipv4_block(hosts=[])])
        new_xml = make_network_xml([
            make_ipv4_block(hosts=["<host mac='52:54:00:00:00:01' name='vm1' ip='192.168.122.10'/>"])
        ])

        old_lvnet = make_mock_lvnet(old_xml, live_xml=old_xml, active=True)
        new_lvnet = make_mock_lvnet(new_xml, live_xml=old_xml, active=True)
        new_lvnet.update.side_effect = libvirt.libvirtError("live update failed")
        session.conn.networkLookupByUUID.return_value = old_lvnet
        session.conn.networkDefineXML.return_value = new_lvnet
        session.conn.listAllDomains.return_value = []

        spec = nixvirt.ObjectSpec.fromDefinition(nc, new_xml, active=True, restart=None)
        spec.define()

        new_lvnet.update.assert_called_once()
        old_lvnet.destroy.assert_called_once()

    def test_object_spec_define_respects_restart_flags_and_inactive_state(self):
        old_xml = make_network_xml([make_ipv4_block(hosts=[])])
        new_xml = make_network_xml([
            make_ipv4_block(hosts=["<host mac='52:54:00:00:00:01' name='vm1' ip='192.168.122.10'/>"])
        ])

        # restart=True always deactivates without live update
        session = make_mock_session()
        nc = nixvirt.NetworkConnection(session)
        old_lvnet = make_mock_lvnet(old_xml, live_xml=old_xml, active=True)
        new_lvnet = make_mock_lvnet(new_xml, live_xml=old_xml, active=True)
        session.conn.networkLookupByUUID.return_value = old_lvnet
        session.conn.networkDefineXML.return_value = new_lvnet
        session.conn.listAllDomains.return_value = []

        spec = nixvirt.ObjectSpec.fromDefinition(nc, new_xml, active=True, restart=True)
        spec.define()
        new_lvnet.update.assert_not_called()
        old_lvnet.destroy.assert_called_once()

        # restart=False never deactivates and never live updates
        session = make_mock_session()
        nc = nixvirt.NetworkConnection(session)
        old_lvnet = make_mock_lvnet(old_xml, live_xml=old_xml, active=True)
        new_lvnet = make_mock_lvnet(new_xml, live_xml=old_xml, active=True)
        session.conn.networkLookupByUUID.return_value = old_lvnet
        session.conn.networkDefineXML.return_value = new_lvnet

        spec = nixvirt.ObjectSpec.fromDefinition(nc, new_xml, active=True, restart=False)
        spec.define()
        new_lvnet.update.assert_not_called()
        old_lvnet.destroy.assert_not_called()

        # Inactive network with restart=None does not call live update
        session = make_mock_session()
        nc = nixvirt.NetworkConnection(session)
        old_lvnet = make_mock_lvnet(old_xml, live_xml=old_xml, active=False)
        new_lvnet = make_mock_lvnet(new_xml, live_xml=old_xml, active=False)
        session.conn.networkLookupByUUID.return_value = old_lvnet
        session.conn.networkDefineXML.return_value = new_lvnet

        spec = nixvirt.ObjectSpec.fromDefinition(nc, new_xml, active=False, restart=None)
        spec.define()
        new_lvnet.update.assert_not_called()
        old_lvnet.destroy.assert_not_called()

    def test_domain_connection_default_try_live_update_is_false(self):
        session = make_mock_session()
        dc = nixvirt.DomainConnection(session)
        self.assertFalse(dc._tryLiveUpdate(mock.MagicMock(), mock.MagicMock()))

    def test_real_libvirt_test_driver_dual_stack_and_diverged_live_update(self):
        conn = libvirt.open("test:///default")
        self.addCleanup(conn.close)

        session = mock.MagicMock()
        session.driver = conn.getType()
        session.verbose = False
        session.conn = conn
        nc = nixvirt.NetworkConnection(session)

        v4_a = "<host mac='52:54:00:aa:bb:01' name='v4a' ip='192.168.122.10'/>"
        v4_b = "<host mac='52:54:00:aa:bb:02' name='v4b' ip='192.168.122.11'/>"
        v4_c = "<host mac='52:54:00:aa:bb:03' name='v4c' ip='192.168.122.12'/>"
        v6_a = "<host id='0:3:0:1:52:54:0:aa:bb:1' name='v6a' ip='fd00:122::10'/>"
        v6_b = "<host id='0:3:0:1:52:54:0:aa:bb:2' name='v6b' ip='fd00:122::11'/>"

        xml_a = make_network_xml([
            make_ipv4_block(hosts=[v4_a]),
            make_ipv6_block(hosts=[v6_a]),
        ], name="dualstack", bridge="virbr99")
        xml_ab = make_network_xml([
            make_ipv4_block(hosts=[v4_a, v4_b]),
            make_ipv6_block(hosts=[v6_a]),
        ], name="dualstack", bridge="virbr99")
        xml_abc = make_network_xml([
            make_ipv4_block(hosts=[v4_a, v4_b, v4_c]),
            make_ipv6_block(hosts=[v6_b]),
        ], name="dualstack", bridge="virbr99")

        # Start network with A (live has v4_a and v6_a)
        lvnet = conn.networkDefineXML(xml_a)
        lvnet.create()

        # Simulate a prior rebuild with restart=false adding v4_b only persistently
        conn.networkDefineXML(xml_ab)

        # Now redefine with v4_a, v4_b, v4_c and replace v6_a with v6_b
        new_lvnet = conn.networkDefineXML(xml_abc)
        vobj = nixvirt.VObject(nc, new_lvnet)

        self.assertTrue(nc._tryLiveUpdate(vobj, nixvirt.xmlToETree(xml_abc)))
        self.assertEqual(new_lvnet.isActive(), 1)
        live_xml = new_lvnet.XMLDesc(0)
        self.assertIn("192.168.122.10", live_xml)
        self.assertIn("192.168.122.11", live_xml)
        self.assertIn("192.168.122.12", live_xml)
        self.assertIn("fd00:122::11", live_xml)
        self.assertNotIn("fd00:122::10", live_xml)


if __name__ == "__main__":
    unittest.main()
