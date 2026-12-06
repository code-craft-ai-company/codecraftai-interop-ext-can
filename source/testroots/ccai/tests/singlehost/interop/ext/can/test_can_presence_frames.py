"""
    Regression tests for frame handling and the presence lifecycle (MYT-349, MYT-555, MYT-731,
    MYT-732, MYT-733, MYT-859).  Frames travel over python-can's in-process ``virtual`` interface through
    the :class:`VirtualCanBus` fixture.
"""

import threading
import time

from datetime import datetime

import can

from ccai import testbase

from ccai.interop.ext.can.cancoordinator import CanCoordinator
from ccai.interop.ext.can.canpresence import CanPresence
from ccai.testshared.interop.ext.can.virtualbus import (
    VirtualCanBus,
    count_presence_monitor_threads,
    join_presence_monitor_threads,
)


FAST_POLL = 0.02
SHORT_WINDOW = 1.0
LONG_WINDOW = 10.0
WAIT_TIMEOUT = 15.0


# ----------------------------------------------------------------------
# MYT-349: error and remote frames
# ----------------------------------------------------------------------

def test_error_and_remote_frames_are_not_device_evidence() -> None:
    """
        An error frame (arbitration id = error class, here CAN_ERR_ACK 0x020) and a remote
        frame do not count as a device being present.
    """
    with VirtualCanBus() as vbus:
        presence = vbus.create_presence(start=True)
        error_window = presence.discover_devices(limit_to=[0x020], window_length=SHORT_WINDOW,
                                                 monitor_interval=FAST_POLL)
        remote_window = presence.discover_devices(limit_to=[0x123], window_length=SHORT_WINDOW,
                                                  monitor_interval=FAST_POLL)

        vbus.peer.send(can.Message(arbitration_id=0x020, is_error_frame=True, data=[0] * 8,
                                   is_extended_id=False))
        vbus.peer.send(can.Message(arbitration_id=0x123, is_remote_frame=True, dlc=2,
                                   is_extended_id=False))

        error_window.wait(timeout=WAIT_TIMEOUT)
        remote_window.wait(timeout=WAIT_TIMEOUT)

        testbase.assert_false(0x020 in error_window.matching_devices)
        testbase.assert_false(0x123 in remote_window.matching_devices)
        testbase.assert_equal(error_window.devices_found, {})

    return


# ----------------------------------------------------------------------
# MYT-555: frame format of sent ids
# ----------------------------------------------------------------------

def test_send_message_infers_an_extended_frame_for_a_29_bit_id() -> None:
    """
        Without ``is_extended_id``, an id above 0x7FF goes out as an extended frame, never as a
        standard frame carrying high id bits.
    """
    with VirtualCanBus() as vbus:
        coordinator = vbus.create_coordinator(connect=True)

        coordinator.send_message(0x18FF50E5, [1, 2])

        received = vbus.recv_on_peer()
        testbase.assert_true(received is not None)
        testbase.assert_true(received.is_extended_id)
        testbase.assert_equal(received.arbitration_id, 0x18FF50E5)

    return


def test_send_message_infers_a_standard_frame_for_an_11_bit_id() -> None:
    """
        Without ``is_extended_id``, an id up to 0x7FF still goes out as a standard frame.
    """
    with VirtualCanBus() as vbus:
        coordinator = vbus.create_coordinator(connect=True)

        coordinator.send_message(0x7FF, [1])

        received = vbus.recv_on_peer()
        testbase.assert_true(received is not None)
        testbase.assert_false(received.is_extended_id)
        testbase.assert_equal(received.arbitration_id, 0x7FF)

    return


def test_send_message_rejects_explicit_standard_frame_with_a_29_bit_id() -> None:
    """
        An explicit ``is_extended_id=False`` with an id above 0x7FF is refused and nothing is sent.
    """
    with VirtualCanBus() as vbus:
        coordinator = vbus.create_coordinator(connect=True)

        with testbase.raises(ValueError):
            coordinator.send_message(0x800, [1], is_extended_id=False)

        testbase.assert_true(vbus.recv_on_peer(timeout=0.2) is None)

    return


def test_send_message_rejects_an_id_beyond_29_bits() -> None:
    """
        An id above 0x1FFFFFFF would spill into the EFF/RTR/ERR flag bits; it is refused.
    """
    with VirtualCanBus() as vbus:
        coordinator = vbus.create_coordinator(connect=True)

        with testbase.raises(ValueError):
            coordinator.send_message(0x20000123, [1], is_extended_id=True)

        with testbase.raises(ValueError):
            coordinator.send_message(0x20000123, [1])

    return


# ----------------------------------------------------------------------
# MYT-731: monitor thread lifecycle
# ----------------------------------------------------------------------

def test_stop_then_start_leaves_one_monitor_thread() -> None:
    """
        ``stop()`` followed immediately by ``start()`` leaves exactly one monitor thread.
    """
    with VirtualCanBus() as vbus:
        join_presence_monitor_threads()
        before = count_presence_monitor_threads()
        presence = vbus.create_presence(start=True)

        presence.stop()
        presence.start()
        time.sleep(0.5)

        testbase.assert_equal(count_presence_monitor_threads() - before, 1)

    return


def test_stop_joins_the_monitor_thread() -> None:
    """
        When ``stop()`` returns, the presence's monitor thread has exited.
    """
    with VirtualCanBus() as vbus:
        join_presence_monitor_threads()
        before = count_presence_monitor_threads()
        presence = vbus.create_presence(start=True)

        presence.stop()

        testbase.assert_equal(count_presence_monitor_threads(), before)

    return


# ----------------------------------------------------------------------
# MYT-732: standard and extended ids are distinct
# ----------------------------------------------------------------------

def test_standard_and_extended_ids_are_distinct() -> None:
    """
        Standard 0x123 and extended 0x00000123 are different identifiers; both are recorded.
    """
    with VirtualCanBus() as vbus:
        presence = vbus.create_presence(start=True)
        window = presence.discover_devices(window_length=SHORT_WINDOW, monitor_interval=FAST_POLL)

        vbus.send_from_peer(0x123, [1], is_extended_id=False)
        vbus.send_from_peer(0x123, [2], is_extended_id=True)
        window.wait(timeout=WAIT_TIMEOUT)

        found = window.devices_found
        testbase.assert_equal(sorted(found.keys()), [(0x123, False), (0x123, True)])
        testbase.assert_equal(bytes(found[(0x123, False)].data), b"\x01")
        testbase.assert_equal(bytes(found[(0x123, True)].data), b"\x02")

    return


def test_tuple_hint_matches_only_its_frame_format() -> None:
    """
        A ``(id, is_extended_id)`` hint is not satisfied by the other frame format; an int hint
        is satisfied by either.
    """
    with VirtualCanBus() as vbus:
        presence = vbus.create_presence(start=True)
        extended_window = presence.discover_devices(limit_to=[(0x123, True)], window_length=SHORT_WINDOW,
                                                    monitor_interval=FAST_POLL)
        int_window = presence.discover_devices(limit_to=[0x123], window_length=LONG_WINDOW,
                                               monitor_interval=FAST_POLL)

        vbus.send_from_peer(0x123, [1], is_extended_id=False)

        int_closed = int_window.wait(timeout=WAIT_TIMEOUT)
        extended_window.wait(timeout=WAIT_TIMEOUT)

        testbase.assert_true(int_closed)
        testbase.assert_false(int_window.matching_devices[0x123].is_extended_id)
        testbase.assert_equal(extended_window.matching_devices, {})

        standard_window = presence.discover_devices(limit_to=[(0x123, False)], window_length=LONG_WINDOW,
                                                    monitor_interval=FAST_POLL)
        vbus.send_from_peer(0x123, [2], is_extended_id=False)
        standard_closed = standard_window.wait(timeout=WAIT_TIMEOUT)

        testbase.assert_true(standard_closed)
        testbase.assert_true((0x123, False) in standard_window.matching_devices)

    return


# ----------------------------------------------------------------------
# MYT-733: unconnected coordinator
# ----------------------------------------------------------------------

def test_start_on_unconnected_coordinator_fails() -> None:
    """
        Starting a presence on a coordinator that was never connected raises ``RuntimeError``
        and starts no monitor thread.
    """
    join_presence_monitor_threads()
    before = count_presence_monitor_threads()
    coordinator = CanCoordinator(channel="ccai-can-unconnected", bustype="virtual")
    presence = CanPresence(coordinator)

    with testbase.raises(RuntimeError):
        presence.start()

    testbase.assert_equal(count_presence_monitor_threads(), before)

    with testbase.raises(RuntimeError):
        presence.discover_devices(window_length=0.1)

    return


def test_presence_stops_when_the_coordinator_disconnects() -> None:
    """
        When the coordinator disconnects under a running presence, the monitor loop stops the
        presence instead of retrying forever while reporting running.
    """
    with VirtualCanBus() as vbus:
        coordinator = vbus.create_coordinator(connect=True)
        presence = vbus.create_presence(coordinator=coordinator, start=True)

        coordinator.disconnect()

        deadline = time.monotonic() + 5.0
        while presence._running and time.monotonic() < deadline:
            time.sleep(0.05)

        testbase.assert_false(presence._running)

        with testbase.raises(RuntimeError):
            presence.discover_devices(window_length=0.1)

    return


# ----------------------------------------------------------------------
# MYT-859: evidence timestamps for interfaces with device-relative stamps
# ----------------------------------------------------------------------

class RelativeTimestampCoordinator:
    """
        Stands in for a connected coordinator on an interface whose frame stamps are relative to
        the adapter's power-up (python-can etas): delivers one frame once :meth:`release` is
        called, then nothing.
    """

    def __init__(self, frame_timestamp: float):
        """
            :param frame_timestamp: The device-relative stamp of the frame, in seconds.
        """
        self._pending = [can.Message(arbitration_id=0x321, data=[1], timestamp=frame_timestamp)]
        self._released = threading.Event()
        return

    def release(self) -> None:
        """
            Lets the frame be received (after the test has opened its window).
        """
        self._released.set()
        return

    @property
    def is_connected(self) -> bool:
        return True

    def receive_message(self, timeout: float = 1.0):
        if self._pending and self._released.is_set():
            rtnval = self._pending.pop()
        else:
            time.sleep(timeout)
            rtnval = None
        return rtnval


def test_evidence_timestamp_is_receive_time_for_device_relative_stamps() -> None:
    """
        A frame stamped 12.5 s (or 0.0 s) after adapter power-up produces evidence stamped with the
        wall-clock receive time, not a 1970 date, and keeps the raw stamp in ``frame_timestamp``.
    """
    for raw in (12.5, 0.0):
        coordinator = RelativeTimestampCoordinator(raw)
        presence = CanPresence(coordinator)
        before = datetime.now()
        presence.start()
        try:
            window = presence.discover_devices(limit_to=[0x321], window_length=LONG_WINDOW,
                                               monitor_interval=FAST_POLL)
            coordinator.release()
            closed = window.wait(timeout=WAIT_TIMEOUT)
            after = datetime.now()
        finally:
            presence.stop()

        testbase.assert_true(closed)
        evidence = window.matching_devices[0x321]
        testbase.assert_true(before <= evidence.timestamp, "raw={} timestamp={}".format(raw, evidence.timestamp))
        testbase.assert_true(evidence.timestamp <= after, "raw={} timestamp={}".format(raw, evidence.timestamp))
        testbase.assert_equal(evidence.frame_timestamp, raw)

    return
