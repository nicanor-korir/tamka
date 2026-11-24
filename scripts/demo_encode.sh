#!/bin/sh
# M7-05: turns the demo recording (apps/web/e2e/demo.spec.ts) into an MP4 and a README GIF.
#
#   sh scripts/demo_encode.sh <dir with demo.webm and demo-timing.json> <out dir>
#
# - Trims the blank frames before the landing page (demo-timing.json → start_s).
# - Speeds the whole walkthrough up evenly if it runs over MAX_S seconds (default 90), so the
#   result is a "90-second demo" whatever the runner's pace was.
# - demo.mp4: H.264, 1280×800, no audio track, faststart (plays in browsers and on GitHub).
# - demo.gif: palette per scene, tried at shrinking sizes until it is under GIF_MAX_MB (default 8).
# Needs ffmpeg and ffprobe. Prints what it made.
set -eu

src=${1:?usage: demo_encode.sh <recording dir> <out dir>}
out=${2:?usage: demo_encode.sh <recording dir> <out dir>}
max_s=${MAX_S:-90}
gif_max_mb=${GIF_MAX_MB:-8}
mkdir -p "$out"

start=0
if [ -f "$src/demo-timing.json" ]; then
  start=$(sed -n 's/.*"start_s": *\([0-9.]*\).*/\1/p' "$src/demo-timing.json" | head -n 1)
  start=${start:-0}
fi

duration=$(ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "$src/demo.webm")
# Some WebM files from a live recorder carry no duration header; count the frames instead.
case $duration in
  ''|N/A) duration=$(ffprobe -v error -count_frames -select_streams v:0 -show_entries stream=nb_read_frames,r_frame_rate -of csv=p=0 "$src/demo.webm" |
    awk -F, '{ split($1, r, "/"); print $2 / (r[1] / r[2]) }') ;;
esac
length=$(awk -v d="$duration" -v s="$start" 'BEGIN { printf "%.2f", d - s }')
speed=$(awk -v l="$length" -v m="$max_s" 'BEGIN { s = l / m; if (s < 1) s = 1; printf "%.4f", s }')
final=$(awk -v l="$length" -v s="$speed" 'BEGIN { printf "%.1f", l / s }')
echo "recording ${duration}s, walkthrough starts at ${start}s, ${length}s long; speed x${speed} → ${final}s"

ffmpeg -hide_banner -loglevel error -y -ss "$start" -i "$src/demo.webm" \
  -vf "setpts=PTS/${speed},scale=1280:-2:flags=lanczos" -an \
  -c:v libx264 -preset slow -crf 24 -pix_fmt yuv420p -movflags +faststart "$out/demo.mp4"

# GIF: mpdecimate drops frames that barely change (a UI is still most of the time; max = one
# kept frame per second, so a long pause keeps its length), written with variable frame timing.
# No dithering: flat UI colours compress better and the codec noise doesn't turn into speckle.
limit=$(awk -v m="$gif_max_mb" 'BEGIN { printf "%d", m * 1024 * 1024 }')
made=""
for setting in "8 800" "6 800" "6 720" "5 640"; do
  # shellcheck disable=SC2086 # split "fps width" into $1 $2
  set -- $setting
  fps=$1
  width=$2
  ffmpeg -hide_banner -loglevel error -y -ss "$start" -i "$src/demo.webm" \
    -vf "setpts=PTS/${speed},fps=${fps},scale=${width}:-2:flags=lanczos,mpdecimate=hi=768:lo=320:frac=0.33:max=${fps},split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle" \
    -fps_mode vfr -loop 0 "$out/demo.gif"
  size=$(wc -c < "$out/demo.gif" | tr -d ' ')
  echo "gif ${width}px ${fps} fps: $((size / 1024)) KB"
  if [ "$size" -le "$limit" ]; then
    made="${width}px ${fps} fps"
    break
  fi
done
if [ -z "$made" ]; then
  echo "no GIF setting fits under ${gif_max_mb} MB; keeping the smallest" >&2
fi

ls -l "$out"
