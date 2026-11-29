"""Small real media fixtures for duration and viewing-rule tests."""
import io
import wave
from fractions import Fraction


def wav_bytes(seconds=5):
    data=io.BytesIO()
    with wave.open(data,'wb') as output:
        output.setnchannels(1);output.setsampwidth(2);output.setframerate(8000)
        output.writeframes(b'\0\0'*int(8000*seconds))
    return data.getvalue()


def video_bytes(seconds=5,format='mp4',codec='mpeg4'):
    import av
    data=io.BytesIO()
    with av.open(data,'w',format=format) as output:
        stream=output.add_stream(codec,rate=4);stream.width=16;stream.height=16;stream.pix_fmt='yuv420p'
        for index in range(int(seconds*4)):
            frame=av.VideoFrame(16,16,'yuv420p')
            for plane in frame.planes:plane.update(b'\x80'*plane.buffer_size)
            frame.pts=index;frame.time_base=Fraction(1,4)
            for packet in stream.encode(frame):output.mux(packet)
        for packet in stream.encode():output.mux(packet)
    return data.getvalue()
