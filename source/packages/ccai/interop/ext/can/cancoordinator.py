"""
    CAN Coordinator implementation.
"""
import logging
from typing import Optional, List, Union

import can

# The largest arbitration id of a standard (11-bit) frame and of an extended (29-bit) frame.
MAX_STANDARD_ID = 0x7FF
MAX_EXTENDED_ID = 0x1FFFFFFF

class CanCoordinator:
    """
    Coordinator for CAN bus interactions.
    """
    def __init__(self, channel: str, bustype: str = 'virtual', bitrate: int = 500000):
        """
        Initializes the CAN Coordinator.

        :param channel: The CAN interface name (e.g., 'can0', 'vcan0').
        :param bustype: The type of bus (e.g., 'socketcan', 'virtual').
        :param bitrate: The bitrate of the CAN bus.
        """
        self._channel = channel
        self._bustype = bustype
        self._bitrate = bitrate
        self._bus: Optional[can.BusABC] = None
        self._logger = logging.getLogger(__name__)

    @property
    def is_connected(self) -> bool:
        """
        Indicates whether the coordinator is connected to the CAN bus.
        """
        rtnval = self._bus is not None
        return rtnval

    def connect(self):
        """
        Connects to the CAN bus.

        :raises: can.CanError
        """
        self._logger.info(f"Connecting to CAN bus {self._channel} ({self._bustype})")
        try:
            # python-can 4.2 renamed the 'bustype' keyword to 'interface' and
            # removes 'bustype' in 5.0; pass the value under its current name.
            self._bus = can.Bus(channel=self._channel, interface=self._bustype, bitrate=self._bitrate)
            self._logger.info("Connected to CAN bus")
        except Exception as e:
            self._logger.error(f"Failed to connect to CAN bus: {e}")
            raise

    def disconnect(self):
        """
        Disconnects from the CAN bus.
        """
        if self._bus:
            self._bus.shutdown()
            self._bus = None
            self._logger.info("Disconnected from CAN bus")

    def send_message(self, arbitration_id: int, data: Union[List[int], bytes], is_extended_id: Optional[bool] = None):
        """
        Sends a message on the CAN bus.

        :param arbitration_id: The ID of the message, 0 to 0x7FF for a standard frame or 0 to 0x1FFFFFFF
                               for an extended frame.
        :param data: The data payload.
        :param is_extended_id: Whether to use extended ID.  When ``None`` (the default), it is inferred
                               from the id as :class:`CanDevice` does: an id above 0x7FF is sent as an
                               extended frame.
        :raises: ValueError when the id does not fit the frame format (an explicit ``is_extended_id=False``
                 with an id above 0x7FF, any id above 0x1FFFFFFF, or a negative id).
        :raises: RuntimeError, can.CanError
        """
        if is_extended_id is None:
            is_extended_id = arbitration_id > MAX_STANDARD_ID

        max_id = MAX_EXTENDED_ID if is_extended_id else MAX_STANDARD_ID
        if arbitration_id < 0 or arbitration_id > max_id:
            frame_format = "an extended" if is_extended_id else "a standard"
            errmsg = "The arbitration id {} does not fit {} frame (0 to {}). is_extended_id={}".format(
                hex(arbitration_id), frame_format, hex(max_id), is_extended_id)
            raise ValueError(errmsg)

        if not self._bus:
            raise RuntimeError("Not connected to CAN bus")

        msg = can.Message(arbitration_id=arbitration_id, data=data, is_extended_id=is_extended_id)
        try:
            self._bus.send(msg)
            self._logger.debug(f"Sent message: {msg}")
        except can.CanError as e:
            self._logger.error(f"Failed to send message: {e}")
            raise

    def receive_message(self, timeout: float = 1.0) -> Optional[can.Message]:
        """
        Receives a message from the CAN bus.

        :param timeout: Time to wait for a message in seconds.
        :return: The received message or None if timeout.
        :raises: RuntimeError
        """
        if not self._bus:
            raise RuntimeError("Not connected to CAN bus")

        return self._bus.recv(timeout)
