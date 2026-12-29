# Makes synthetic clips, a click track and lyrics in ./demo, so the tools can be tried without any real footage.
import os, subprocess
os.makedirs('demo', exist_ok=True)
for i, src in enumerate(('testsrc2', 'smptehdbars', 'mandelbrot')):
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'{src}=s=1080x1920:r=30', '-t', '12', '-c:v', 'libx264', '-preset', 'ultrafast',
                    '-pix_fmt', 'yuv420p', f'demo/clip{i + 1}.mp4'], check=True)
subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', "aevalsrc='0.6*sin(2*PI*880*t)*lt(mod(t,0.5),0.04)':s=44100", '-t', '14', 'demo/music.wav'], check=True)
open('demo/lyrics.lrc', 'w', encoding='utf-8').write('[00:01.00]first line\n[00:04.00]second line\n[00:07.00]\n')
print('demo/ is ready: python scripts/wide.py examples/demo.json --dry-run')
