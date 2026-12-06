
"""
    .. module:: candeviceevidence
    :platform: Darwin, Linux, Unix, Windows
    :synopsis: Module containing the CanDeviceEvidence object.
    
    .. moduleauthor:: Myron Walker <myron.walker@gmail.com>
    
"""

__author__ = "Myron Walker"
__copyright__ = "Copyright 2025, Code Craft AI LLC"
__credits__ = []

from typing import Dict, Optional, Any
from datetime import datetime

class CanDeviceEvidence:
    """
        A :class:`CanDeviceEvidence` object is used to track evidence of the current state of CAN devices.
    """

    def __init__(self, arbitration_id: int, timestamp: Optional[datetime] = None, 
                 data: Optional[bytes] = None, is_extended_id: bool = False,
                 frame_timestamp: Optional[float] = None):
        """
            Initialize evidence.

            :param arbitration_id: The arbitration id of the frame.
            :param timestamp: The wall-clock time the frame was received; defaults to now.
            :param data: The frame payload.
            :param is_extended_id: Whether the frame carries a 29-bit id.
            :param frame_timestamp: The raw timestamp python-can reported for the frame, in seconds.  Its
                                    reference point depends on the interface (epoch time for socketcan and
                                    virtual, time since adapter power-up for some hardware interfaces).
        """
        self._arbitration_id = arbitration_id
        self._timestamp = timestamp if timestamp else datetime.now()
        self._data = data
        self._is_extended_id = is_extended_id
        self._frame_timestamp = frame_timestamp

    @property
    def arbitration_id(self) -> int:
        return self._arbitration_id

    @property
    def timestamp(self) -> datetime:
        return self._timestamp
        
    @property
    def frame_timestamp(self) -> Optional[float]:
        """
            The raw timestamp python-can reported for the frame, in seconds, or ``None``.  It is
            interface dependent; use :attr:`timestamp` for the wall-clock receive time.
        """
        return self._frame_timestamp

    @property
    def data(self) -> Optional[bytes]:
        return self._data
        
    @property
    def is_extended_id(self) -> bool:
        return self._is_extended_id
    
    def as_dict(self) -> Dict[str, Any]:
        return {
            "arbitration_id": self._arbitration_id,
            "timestamp": self._timestamp.isoformat(),
            "data": self._data.hex() if self._data else None,
            "is_extended_id": self._is_extended_id
        }

    def __str__(self):
        return f"<CanDeviceEvidence id={hex(self._arbitration_id)} ext={self._is_extended_id}>"
