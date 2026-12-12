import os
import uuid

import requests
import srt_equalizer
import assemblyai as aai
import pydub
from typing import List
from termcolor import colored
from dotenv import load_dotenv
from datetime import timedelta
import ffmpeg

from paths import TEMP_DIR, FRONTEND_DIR, SUBTITLES_DIR, ENV_PATH


load_dotenv(ENV_PATH)

ASSEMBLY_AI_API_KEY = os.getenv("ASSEMBLY_AI_API_KEY")


def save_video(video_url: str, count: int, directory: str = TEMP_DIR):
    """Saves a video from a given URL and returns the path to the video.

    Saves a video from a given URL and returns the path to the video.

    Args:
        video_url (str): The URL of the video to save.
        directory (str): The path of the temporary directory to save the video to

    Returns:
        str: The path to the saved video.
    """
    video_id = str(count)
    os.makedirs(directory, exist_ok=True)
    video_path = os.path.join(directory, f"{video_id}.mp4")
    with open(video_path, "wb") as f:
        f.write(requests.get(video_url).content)

    return video_path


def __generate_subtitles_assemblyai(audio_path: str, voice: str) -> str:
    """Generates subtitles from a given audio file and returns the path to the subtitles.

    Args:
        audio_path (str): The path to the audio file to generate subtitles from.

    Returns:
        str: The generated subtitles
    """
    language_mapping = {
        "br": "pt",
        "id": "en",  # AssemblyAI doesn't have Indonesian
        "jp": "ja",
        "kr": "ko",
    }

    if voice in language_mapping:
        lang_code = language_mapping[voice]
    else:
        lang_code = voice

    aai.settings.api_key = ASSEMBLY_AI_API_KEY
    config = aai.TranscriptionConfig(language_code=lang_code)
    transcriber = aai.Transcriber(config=config)
    transcript = transcriber.transcribe(audio_path)
    subtitles = transcript.export_subtitles_srt()

    return subtitles


def __generate_subtitles_locally(sentences: List[str], audio_files: List[str]) -> str:
    """Generates subtitles from a given audio file and returns the path to the subtitles.

    Args:
        sentences (List[str]): all the sentences said out loud in the audio files
        audio_files (List[str]): all the paths to the individual audio files which will make up the final audio track
    Returns:
        str: The generated subtitles
    """

    def convert_to_srt_time_format(total_seconds):
        return srt_time_format(total_seconds)

    start_time = 0
    subtitles = []

    for i, (sentence, audio_file) in enumerate(zip(sentences, audio_files), start=1):
      
        # Get the duration of the audio stream in seconds
        duration = pydub.AudioSegment.from_mp3(audio_file).duration_seconds
        end_time = start_time + duration

        # Format: subtitle index, start time --> end time, sentence
        subtitle_entry = (
            f"{i}\n{convert_to_srt_time_format(start_time)} --> {convert_to_srt_time_format(end_time)}\n{sentence}\n"
        )
        subtitles.append(subtitle_entry)
        start_time += duration  # Update start time for the next subtitle

    return "\n".join(subtitles)


def generate_subtitles(audio_path: str, sentences: List[str], audio_clips: List[str], voice: str) -> str:
    """Generates subtitles from a given audio file and returns the path to the subtitles.

    Args:
        audio_path (str): The path to the audio file to generate subtitles from.
        sentences (List[str]): all the sentences said out loud in the audio clips
        audio_clips (List[AudioFileClip]): all the individual audio clips which will make up the final audio track

    Returns:
        str: The path to the generated subtitles.
    """

    def equalize_subtitles(srt_path: str, max_chars: int = 10) -> None:
        # Equalize subtitles. Cosmetic only: if it fails (srt_equalizer
        # rejects paths outside the working directory), keep the
        # original subtitles instead of losing them altogether.
        try:
            srt_equalizer.equalize_srt_file(srt_path, srt_path, max_chars)
        except Exception as e:
            print(colored(f"[-] Could not equalize subtitles, keeping original: {e}", "red"))

    # Save subtitles
    os.makedirs(SUBTITLES_DIR, exist_ok=True)
    subtitles_path = os.path.join(SUBTITLES_DIR, f"{uuid.uuid4()}.srt")

    if ASSEMBLY_AI_API_KEY is not None and ASSEMBLY_AI_API_KEY != "":
        print(colored("[+] Creating subtitles using AssemblyAI", "blue"))
        subtitles = __generate_subtitles_assemblyai(audio_path, voice)
    else:
        print(colored("[+] Creating subtitles locally", "blue"))
        subtitles = __generate_subtitles_locally(sentences, audio_clips)
        # print(colored("[-] Local subtitle generation has been disabled for the time being.", "red"))
        # print(colored("[-] Exiting.", "red"))
        # sys.exit(1)

    with open(subtitles_path, "w") as file:
        file.write(subtitles)

    # Equalize subtitles
    equalize_subtitles(subtitles_path)

    print(colored("[+] Subtitles generated.", "green"))

    return subtitles_path


def resize_to_format(video_path, input_duration, idx, target_ratio, out_width, out_height):
    """Crop and resize a clip to the given aspect ratio and resolution.

    The two original functions did the same thing with different
    constants: if the clip is wider than the target ratio, its width
    is cropped to target_ratio * height; otherwise its height is
    cropped to width / target_ratio. At exactly the target ratio both
    branches yield the original dimensions.
    """
    probe = ffmpeg.probe(video_path)
    video_stream = next(s for s in probe["streams"] if s["codec_type"] == "video")

    width = video_stream["width"]
    height = video_stream["height"]

    # Calculate aspect ratio
    aspect_ratio = width / height

    # Determine cropping and resizing parameters
    if aspect_ratio > target_ratio:  # Video is wider than the target ratio
        new_height = height
        new_width = round(target_ratio * height)  # Maintain aspect ratio
    else:  # Video is narrower than the target ratio
        new_width = width
        new_height = round(width / target_ratio)  # Maintain aspect ratio

    # Ensure new dimensions are within valid ranges to avoid errors
    new_width = max(new_width, 1)  # Minimum width of 1 pixel
    new_height = max(new_height, 1)  # Minimum height of 1 pixel

    # Calculate x and y coordinates for centered cropping
    x = (width - new_width) // 2
    y = (height - new_height) // 2

    (
        ffmpeg.input(video_path, ss=0, t=input_duration)
        .video
        # Remove audio
        .filter("crop", w=new_width, h=new_height, x=x, y=y)  # Crop to the same aspect ratio
        .filter("scale", out_width, out_height)  # Resize to the same resolution
        .filter("fps", fps=30)  # Set fps to 30
        .output(
            os.path.join(TEMP_DIR, f"{idx}.mpg"),
            vcodec="libx264",
            preset="ultrafast",
            format="mp4",
        )
        .run()
    )


def resize_to_portrait(video_path, input_duration, idx):
    resize_to_format(video_path, input_duration, idx, 0.5625, 1080, 1920)


def resize_to_landscape(video_path, input_duration, idx):
    resize_to_format(video_path, input_duration, idx, 1.7777, 1920, 1080)


def loop_video(input_file, req_dur):
    """
    Loops an input video and creates an output of specified duration with the same filename.

    Args:
      input_file: Path to the input video file (e.g., "input.mp4").
      req_dur: The requested duration of the output video in seconds (float).
    """

    # Generate a unique temporary filename within the same directory
    base, ext = os.path.splitext(input_file)
    temp_filename = f"{base}_temp.{ext}"

    stream = ffmpeg.input(input_file)
    output = ffmpeg.output(stream, temp_filename, loop=-1, t=req_dur, c="copy")
    ffmpeg.run(output)

    # Overwrite the original file with the temporary file
    os.replace(temp_filename, input_file)


def combine_videos(
    video_paths: List[str],
    max_duration: int,
    vformat: str,
) -> str:
    """
    Combines a list of videos into one video and returns the path to the combined video.

    Args:
        video_paths (List): A list of paths to the videos to combine.
        max_duration (int): The maximum duration of the combined video.
        max_clip_duration (int): The maximum duration of each clip.
        threads (int): The number of threads to use for the video processing.

    Returns:
        str: The path to the combined video.
    """

    print(video_paths)

    video_id = "videoseq"
    combined_video_path = os.path.join(TEMP_DIR, f"{video_id}.mp4")

    # Required duration of each clip
    req_dur = max_duration / len(video_paths)

    print(colored("[+] Combining videos...", "blue"))
    print(colored(f"[+] Each clip will be maximum {req_dur} seconds long.", "blue"))
    print(colored(f"[+] Each clip will be maximum {req_dur} seconds long.", "blue"))

    tot_dur = 0

    idx = 1

    while tot_dur < max_duration:
        for video_path in video_paths:
            if tot_dur > max_duration:
                break

            print(colored("[+] Working on part " + str(idx), "blue"))
            # Get the duration of the input stream
            iprobe = ffmpeg.probe(video_path)
            input_duration = float(iprobe["format"]["duration"])
            if input_duration < req_dur:
                loop_video(video_path, req_dur)
            input_duration = float(iprobe["format"]["duration"])
            # Check if clip is longer than the remaining audio
            if (max_duration - tot_dur) < input_duration:
                input_duration = max_duration - tot_dur
            if req_dur < input_duration:
                input_duration = req_dur
            if input_duration == 0:
                break

            print("This clip duration after: " + str(input_duration))

            # Apply filters to single clips
            if vformat == "landscape":
                resize_to_landscape(video_path, input_duration, idx)
            elif vformat == "portrait":
                resize_to_portrait(video_path, input_duration, idx)
            else:
                print(colored("Something is wrong with video mode..", "red"))
                break
            # Increment duration until it meets the audio duration from TTS
            tot_dur += input_duration
            idx += 1

            # Write the clips to the main video
    print(colored("[+] Merging " + str(idx) + " videos..", "blue"))

    input_paths = []
    for f in os.listdir(TEMP_DIR):
        if f.endswith(".mpg"):
            input_paths.append(os.path.join(TEMP_DIR, f))
    concat_path = os.path.join(TEMP_DIR, "concat.txt")
    with open(concat_path, "w") as concat_file:
        concat_file.writelines(
            "file '%s'\n" % input_path.replace("'", "'\\''")
            for input_path in input_paths
        )
    ffmpeg.input(concat_path, format="concat", safe=0).output(combined_video_path, c="copy", an=None).run()

    print(colored("[+] Successfully merged", "green"))

    return combined_video_path

    # Concatenate videos


def generate_video(
    combined_video_path: str,
    tts_path: str,
    subtitles_path: str,
    subtitles_position: str,
) -> str:
    """This function creates the final video, with subtitles and audio.



    Args:
        combined_video_path (str): The path to the combined video.
        tts_path (str): The path to the text-to-speech audio.
        subtitles_path (str): The path to the subtitles.
        threads (int): The number of threads to use for the video processing.
        subtitles_position (str): The position of the subtitles.

    Returns:
        str: The path to the final video.
    """

    # Create a stream object from the combined video
    video_stream = ffmpeg.input(combined_video_path)

    # Create a stream object from the text-to-speech audio
    duration = pydub.AudioSegment.from_mp3(tts_path).duration_seconds
    audio_stream = ffmpeg.input(tts_path, t=duration)

    # Add the subtitles to the video stream using the subtitles filter
    # You can adjust the font, size, color, etc. of the subtitles using the options argument
    if subtitles_path and os.path.exists(subtitles_path):
        video_stream = video_stream.filter(
            "subtitles",
            subtitles_path,
            **{
                "force_style": f"FontName=bold_font,FontSize=18,PrimaryColour=&H00FFFF,OutlineColour=&H000000,Outline=1,Alignment={subtitles_position}"
            },
        )
    else:
        print(colored(f"[-] Subtitles file not found, continuing without: {subtitles_path}", "red"))

    # Merge the video and audio streams into one output stream
    output_path = os.path.join(FRONTEND_DIR, "output.mp4")
    output_stream = ffmpeg.output(
        video_stream,
        audio_stream,
        output_path,
        vcodec="libx264",
        preset="ultrafast",
    )

    # Run the ffmpeg command and generate the output file
    ffmpeg.run(output_stream, overwrite_output=True)

    return output_path


def srt_time_format(total_seconds):
    """Seconds -> SRT timestamp HH:MM:SS,mmm."""
    total_ms = int(round(max(0.0, float(total_seconds)) * 1000))
    hours, rem = divmod(total_ms, 3600000)
    minutes, rem = divmod(rem, 60000)
    seconds, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{ms:03d}"


def write_subtitles_from_timings(entries):
    """Write an SRT file from [(start, end, text), ...] real timings."""
    os.makedirs(SUBTITLES_DIR, exist_ok=True)
    subtitles_path = os.path.join(SUBTITLES_DIR, f"{uuid.uuid4()}.srt")
    blocks = []
    for i, (start, end, text) in enumerate(entries, start=1):
        blocks.append(
            f"{i}\n{srt_time_format(start)} --> {srt_time_format(end)}\n{text}\n"
        )
    with open(subtitles_path, "w") as f:
        f.write("\n".join(blocks))
    try:
        srt_equalizer.equalize_srt_file(subtitles_path, subtitles_path, 10)
    except Exception as e:
        print(colored(f"[-] Could not equalize subtitles, keeping original: {e}", "red"))
    return subtitles_path


def _render_segment(clip_path, clip_type, quota, idx, vformat, out_dir):
    """Render one clip/image to exactly quota seconds, cropped/resized."""
    if vformat == "landscape":
        target_ratio, out_w, out_h = 1.7777, 1920, 1080
    else:
        target_ratio, out_w, out_h = 0.5625, 1080, 1920
    probe = ffmpeg.probe(clip_path)
    stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    width, height = stream["width"], stream["height"]
    if width / height > target_ratio:
        new_height, new_width = height, round(target_ratio * height)
    else:
        new_width, new_height = width, round(width / target_ratio)
    new_width, new_height = max(new_width, 1), max(new_height, 1)
    x, y = (width - new_width) // 2, (height - new_height) // 2

    out_path = os.path.join(out_dir, f"segment_{idx:04d}.mpg")
    if clip_type == "photo":
        # Ken Burns: slow zoom (in on even segments, out on odd) so a
        # still photo does not sit frozen for the whole scene. Upscale
        # first; zoompan on a small image jitters. setrange+format
        # convert JPEG full-range yuvj420p to the limited-range
        # yuv420p of the video segments this gets concat-copied with
        # (a bare pix_fmt output option does not convert).
        frames = max(1, round(quota * 30))
        zoom_step = 0.35 / frames
        if idx % 2 == 0:
            zoom = f"min(1+{zoom_step:.6f}*on,1.35)"
        else:
            zoom = f"max(1.35-{zoom_step:.6f}*on,1)"
        (
            ffmpeg.input(clip_path)
            .video
            .filter("crop", w=new_width, h=new_height, x=x, y=y)
            .filter("scale", out_w * 2, out_h * 2)
            .filter(
                "zoompan", z=zoom, d=frames,
                x="iw/2-(iw/zoom/2)", y="ih/2-(ih/zoom/2)",
                s=f"{out_w}x{out_h}", fps=30,
            )
            .filter("setrange", "limited")
            .filter("format", "yuv420p")
            .output(out_path, vcodec="libx264", preset="ultrafast",
                    format="mp4", t=quota)
            .overwrite_output()
            .run(quiet=True)
        )
        return out_path
    # stream_loop repeats short clips; t cuts long ones to the quota.
    source = ffmpeg.input(clip_path, stream_loop=-1, t=quota)
    (
        source.video
        .filter("crop", w=new_width, h=new_height, x=x, y=y)
        .filter("scale", out_w, out_h)
        .filter("fps", fps=30)
        .output(out_path, vcodec="libx264", preset="ultrafast", format="mp4")
        .overwrite_output()
        .run(quiet=True)
    )
    return out_path


def combine_scenes(scene_clips, vformat):
    """Combine selected clips scene by scene at exact scene durations.

    scene_clips: [{"duration": seconds,
                   "clips": [{"path":..., "type":"video"|"photo",
                              "duration": seconds}, ...]}, ...]
    Each scene's clips share its duration proportionally to their own
    durations (equal split when unknown); see scenes.clip_quotas.
    Returns the combined video path.
    """
    import scenes as _scenes

    out_dir = os.path.join(TEMP_DIR, "scene_segments")
    os.makedirs(out_dir, exist_ok=True)
    for old in os.listdir(out_dir):
        os.remove(os.path.join(out_dir, old))

    segment_paths = []
    idx = 0
    for scene in scene_clips:
        quotas = _scenes.clip_quotas(scene["clips"], scene["duration"])
        for clip, quota in zip(scene["clips"], quotas):
            if quota <= 0:
                continue
            idx += 1
            print(colored(f"[+] Scene segment {idx}: {quota:.2f}s from {clip['path']}", "blue"))
            segment_paths.append(
                _render_segment(clip["path"], clip.get("type", "video"),
                                quota, idx, vformat, out_dir)
            )
    if not segment_paths:
        raise ValueError("combine_scenes: no clips to combine")

    combined_video_path = os.path.join(TEMP_DIR, "videoseq.mp4")
    concat_path = os.path.join(out_dir, "concat.txt")
    with open(concat_path, "w") as concat_file:
        concat_file.writelines(
            "file '%s'\n" % p.replace("'", "'\\''") for p in segment_paths
        )
    (
        ffmpeg.input(concat_path, format="concat", safe=0)
        .output(combined_video_path, c="copy", an=None)
        .overwrite_output()
        .run(quiet=True)
    )
    print(colored("[+] Successfully merged scenes", "green"))
    return combined_video_path
