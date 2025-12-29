"""
src/utils/telephony_utils.py

Utilities for RTP helpers and audio processing.

This module provides helpers for working with RTP μ-law audio payloads.
RTP constants are centralized in env_config.EnvConfig.
"""

from struct import Struct

from env_config import EnvConfig


# RTP header struct for packing/unpacking
_def_rtp_hdr: Struct = Struct(format="!BBHII")


def rtp_strip_header(datagram: bytes) -> bytes:
    """
    Return the RTP payload by removing the fixed 12-byte RTP header. For
    well-formed RTP packets, μ-law audio follows immediately after the header.
    If a too-short packet arrives, return an empty payload to signal a no-op
    to the caller.
    Args:
        datagram: bytes containing the RTP packet.
    Returns:
        bytes: RTP payload.
    """
    if len(datagram) < EnvConfig.RTP_HEADER_LEN:
        return b""
    return datagram[EnvConfig.RTP_HEADER_LEN:]


def rtp_build(
    payload: bytes,
    seq: int,
    ts: int,
    ssrc: int,
    marker: int = 0,
) -> bytes:
    """
    Build a minimal RTP packet containing μ-law audio in the payload.
    Args:
        payload: bytes containing the μ-law audio payload.
        seq: int representing the sequence number of the packet. Advances by 1 per packet (16-bit wraparound).
        ts: int representing the timestamp of the packet. Advances by samples per frame (32-bit wraparound).
        ssrc: int representing the source of the packet. Identifies the stream.
        marker: int representing the marker of the packet. Set to 1 to indicate a talkspurt start 
            (optional; used here to mark the first "real" frame after periods of silence/fillers).
    Returns:
        bytes: RTP packet.
    """
    # version 2, no padding, no extensions, cc=0
    v_p_x_cc = (EnvConfig.RTP_VERSION << 6) | 0
    # m bit + payload type
    m_pt = ((1 if marker else 0) << 7) | (EnvConfig.RTP_PT_PCMU & 0x7F)
    # pack the header
    header = _def_rtp_hdr.pack(
        v_p_x_cc,
        m_pt,
        seq & 0xFFFF,
        ts & 0xFFFFFFFF,
        ssrc
    )
    # append the payload
    return header + payload
