
"""
    CAN Presence implementation.
"""
import logging
import threading
import uuid
import weakref
from typing import List, Set, Dict, Optional, Tuple, Union
from datetime import datetime, timedelta

from ccai.interop.ext.can.cancoordinator import CanCoordinator
from ccai.interop.ext.can.cansearchwindow import CanSearchWindow
from ccai.interop.ext.can.candeviceevidence import CanDeviceEvidence

# The time in seconds the monitor loop pauses after a receive error before it tries again.
MONITOR_ERROR_PAUSE = 1.0


class CanPresence:
    """
    Handles presence detection on the CAN bus using a background monitoring thread.

    Devices are keyed by ``(arbitration_id, is_extended_id)``: a standard frame with id 0x123 and an
    extended frame with id 0x00000123 are different identifiers.  Error frames and remote (RTR) frames
    are not evidence of a device and are ignored.
    """
    def __init__(self, coordinator: CanCoordinator):
        """
        Initializes the CAN Presence detector.

        :param coordinator: The CAN Coordinator instance.
        """
        self._coordinator = coordinator
        self._logger = logging.getLogger(__name__)

        self._lock = threading.Lock()
        self._running = False
        self._monitor_thread = None
        self._monitor_stop: Optional[threading.Event] = None
        
        self._detected_ids: Set[int] = set()
        self._active_devices: Dict[Tuple[int, bool], CanDeviceEvidence] = {}
        
        self._search_windows: Dict[str, weakref.ref] = {}


    def start(self):
        """
        Starts the CAN bus monitoring thread.

        :raises: RuntimeError when the coordinator is not connected to the CAN bus.
        """
        if not self._coordinator.is_connected:
            raise RuntimeError("CanPresence cannot start, the coordinator is not connected to the CAN bus. Call connect().")

        with self._lock:
            if self._running:
                return

            previous_thread = self._monitor_thread

        # A previous monitor thread was told to stop by 'stop'; wait for it to end so a stop followed by a
        # start never leaves two monitor threads reading the bus.
        if previous_thread is not None and previous_thread is not threading.current_thread():
            previous_thread.join()

        with self._lock:
            if self._running:
                return

            self._running = True

            # Every monitor thread gets its own stop flag, so a thread that has been stopped can never be
            # revived by a later start.
            self._monitor_stop = threading.Event()

            # Start background thread
            self._monitor_thread = threading.Thread(target=self._monitor_loop, args=(self._monitor_stop,),
                                                    daemon=True, name="am-can-presence-mon")
            self._monitor_thread.start()
            
            self._logger.info("CAN Presence monitoring started.")

        return

    def stop(self):
        """
        Stops the CAN bus monitoring thread and waits for it to exit (it polls the bus every 0.1 seconds).
        """
        with self._lock:
            if not self._running:
                return
            self._running = False
            monitor_stop = self._monitor_stop
            monitor_thread = self._monitor_thread

        if monitor_stop is not None:
            monitor_stop.set()

        # The thread is joined outside the lock because the monitor loop takes the lock.
        if monitor_thread is not None and monitor_thread is not threading.current_thread():
            monitor_thread.join()

        self._logger.info("CAN Presence monitoring stopped.")

        return

    def discover_devices(self, limit_to: List[Union[int, Tuple[int, bool]]]=None, window_length: float = 2.0,
                         monitor_interval: float = 0.5) -> CanSearchWindow:
        """
        Opens a search window for devices.
        Returns a CanSearchWindow.

        :param limit_to: Optional list of devices to wait for.  An entry is either an arbitration id
                         (``int``), which matches a standard or an extended frame with that id, or an
                         ``(arbitration_id, is_extended_id)`` tuple, which matches only that frame format.
        :param window_length: The length of the search window in seconds.
        :param monitor_interval: The interval in seconds at which the window checks for matches.

        :returns: The search window.  Its ``devices_found`` is keyed by ``(arbitration_id, is_extended_id)``
                  and its ``matching_devices`` by the ``limit_to`` entry that matched.
        """
        if not self._running:
             raise RuntimeError("CanPresence must be running. Call start().")

        start = datetime.now()
        end = start + timedelta(seconds=window_length)
        wid = str(uuid.uuid4())

        window = CanSearchWindow(self, wid, start, end, monitor_interval, limit_to=limit_to)
        
        with self._lock:
            self._search_windows[wid] = weakref.ref(window)
        
        window.start()
        return window

    def _monitor_loop(self, monitor_stop: threading.Event):
        """
        Background loop to read CAN messages.

        :param monitor_stop: The stop flag of this monitor thread.
        """
        while not monitor_stop.is_set():
            
            # Read message with short timeout
            try:
                msg = self._coordinator.receive_message(timeout=0.1)

                if msg and (getattr(msg, 'is_error_frame', False) or getattr(msg, 'is_remote_frame', False)):
                    # An error frame carries the error class in its arbitration id and a remote frame is a
                    # request for data; neither is evidence that a device with that id is present.
                    self._logger.debug(f"Ignoring CAN error or remote frame: {msg}")
                    msg = None

                if msg:
                    # The evidence is stamped with the wall-clock receive time.  The frame's own stamp is not
                    # comparable across interfaces (some report seconds since the adapter powered up rather
                    # than epoch time), so it is kept as-is in 'frame_timestamp'.
                    timestamp = datetime.now()
                    frame_timestamp = getattr(msg, 'timestamp', None)
                    
                    arbitration_id = msg.arbitration_id
                    data = getattr(msg, 'data', None)
                    is_extended = getattr(msg, 'is_extended_id', False)
                    
                    evidence = CanDeviceEvidence(arbitration_id, timestamp, data, is_extended,
                                                 frame_timestamp=frame_timestamp)
                    
                    with self._lock:
                        self._detected_ids.add(arbitration_id)
                        self._active_devices[(arbitration_id, is_extended)] = evidence
                        
                        # Notify windows
                        to_remove = []
                        for wid, wref in self._search_windows.items():
                            window = wref()
                            if window:
                                if window.is_active():
                                    window.add_evidence(evidence)
                            else:
                                to_remove.append(wid)
                        
                        for wid in to_remove:
                            del self._search_windows[wid]
                            
            except Exception as e:
                if not self._coordinator.is_connected:
                    # The bus went away; retrying cannot succeed, so the presence stops instead of
                    # reporting running while it monitors nothing.
                    self._logger.error(f"CAN presence monitoring stopped, the coordinator is no longer connected: {e}")
                    with self._lock:
                        if self._monitor_stop is monitor_stop:
                            self._running = False
                    break

                self._logger.error(f"Error in CAN monitor loop: {e}")
                monitor_stop.wait(MONITOR_ERROR_PAUSE) # Prevent tight loop on repeated error
                
        return
