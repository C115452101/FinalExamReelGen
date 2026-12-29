# FinalExamReelGen

FinalExamReelGen turns a technical question into a 30-second vertical video so creators can teach viewers something new while they scroll.

**[Watch the project demo on YouTube](https://youtu.be/dLb-1W2USg4)** · [View the generated reel (MP4)](examples/ReelWindTurbinesEnglish.mp4)

<!-- Replace VIDEO_ID with the ID of your final YouTube presentation. -->

**How do wind turbines work?** I entered this question in the app. Two minutes later, I had a narrated reel that starts with the shape of a blade and ends with electricity generation.

![Four frames from the wind turbine reel showing the blades, aerodynamic lift, a gearbox illustration and power lines, with the spoken words highlighted](images/scenes.jpg)

| Generation time | Video length | Scenes | Format |
| --- | --- | --- | --- |
| 126 seconds | 29.73 seconds | 6 | 1080 × 1920 · 30 fps |

*Results from one English demo using a synthetic Edge TTS voice. The timings are for this run.*

## 1. The problem and who it is for

During my exchange semester in Taiwan, I often saw people watching short videos on the train, in shops and between classes. I started wondering how much someone could learn in the time they already spend scrolling. Could a single reel explain why wind turbine blades look like airplane wings?

I built this app for people who want to run an educational account on Instagram or TikTok. Even a short video takes time to script, narrate, illustrate and edit. The generator handles those steps so creators can focus on choosing interesting questions and checking the answers. They review the finished reel and publish it on their own accounts.

## 2. What it does

![Gradio interface with a question about wind turbines, language and voice controls, and a preview area](images/gradio.png)

1. **Ask a question.** Choose English, German or Mandarin Chinese (Taiwan, Traditional Chinese subtitles).
2. **Choose a voice.** Select Edge TTS or Gemini TTS and click **Generate reel**.
3. **Review the result.** Follow the live log, read the script, play the captioned video and download the MP4.

## 3. How it works

![System architecture showing how the storyboard, narration, captions and stock media become a finished reel](images/architecture.png)

The app runs locally in Python. Gradio provides the browser interface. The standard demo skips optional web research, so the log begins at step 4. Gemini writes the script from its existing knowledge.

| Step | Component | What it contributes |
| --- | --- | --- |
| 4 | Gemini | Turns the question into six scenes with narration, visual descriptions, English search terms and a five-second target for each scene. Python validates the response. |
| 5 | Edge TTS or Gemini TTS | Reads the full script in one take. The resulting recording determines the timing of the video. |
| 5–6 | faster-whisper | Estimates word timestamps. Python matches them to the script to time the captions and scene changes. |
| 7 | Pixabay API | Finds stock photos and video previews for each scene. The search favors vertical media. |
| 8–9 | CLIP and Python | Compare previews with the scene description, rank the matches and give unused media priority. |
| 10 | FFmpeg and FFprobe | Fit the visuals to the narration, animate still images, highlight spoken words, export the MP4 and check its duration. |

### What I built around the models

I used pretrained models. Most of my work involved deciding how to handle disagreements between their outputs. What happens when Whisper hears two words as one? What if the highest-ranked video has already appeared? The following examples show how the app makes those decisions.

<details>
<summary><strong>How do the captions stay in sync when Whisper gets a word wrong?</strong></summary>

In a German reel about vinyl records, the script contained *Rille Musik*. Whisper heard *Rillemusik*. Replacing words one by one would shift every subsequent match by one position.

I kept the original script for the subtitles and used Whisper for timing. The [alignment code](subtitle_generator.py) compares normalized character sequences and estimates timestamps for unmatched characters between known matches. It stops if fewer than 65% of the script characters match overall or fewer than 40% match in one scene. These thresholds are safeguards I chose for this project.

The [audio code](tts_generator.py) cuts halfway between the last word of one scene and the first word of the next. A sentence can take longer than five seconds without being cut off. Generating one continuous recording also reduced the number of speech requests from six to one per attempt.

</details>

<details>
<summary><strong>How does CLIP choose between a photo and a video?</strong></summary>

For each scene, the [Pixabay collector](pixabay_collector.py) requests up to five photos and five video thumbnails. It uses English search terms even when the narration is in German or Mandarin.

CLIP has two encoders. One converts the English scene description (<code>image_prompt</code>) into a vector. The other converts each preview into a vector in the same space. The [ranking code](clip_selector.py) normalizes these vectors and computes their dot product, which gives the cosine similarity. A higher score means a closer match to the description. It is not a probability that the scene is correct.

In an early Mandarin test, the same video appeared in four scenes. I added a [selection step](media_selector.py) that tracks each item's media type and Pixabay ID. It tries unused candidates in descending score order. A second-ranked photo can therefore beat a previously used video. The app can reuse an item if no unused option downloads successfully.

</details>

## 4. Results and limitations

**Wind turbine reel.** At 11 seconds the viewer sees the blades while the narrator explains lift. At 16 seconds the scene switches to gears as the narrator introduces the gearbox. At 23 seconds, however, the narrator mentions a generator while the viewer sees power lines. The footage illustrates electricity distribution but leaves the generator's role unexplained.

**Solar cell test.** An earlier run exposed a limitation of visual ranking. The fifth scene needed to show electrons moving through a wire. The search returned five videos, and the highest-scoring one showed an airport escalator.

<details>
<summary><strong>See all five candidates and their CLIP scores</strong></summary>

The search phrase was <code>electrons moving wire</code>. The descriptions below summarize the Pixabay tags. Scores come from the saved run and are rounded to three decimal places.

| CLIP rank | Pixabay result | Original search rank | Cosine similarity |
| --- | --- | --- | --- |
| 1 | [Airport escalator](https://pixabay.com/videos/id-3593/) | 1 | 0.245 |
| 2 | [Blurred escalators](https://pixabay.com/videos/id-286/) | 4 | 0.222 |
| 3 | [Shopping center escalator](https://pixabay.com/videos/id-280/) | 2 | 0.213 |
| 4 | [Railway station](https://pixabay.com/videos/id-32000/) | 3 | 0.209 |
| 5 | [Construction site](https://pixabay.com/videos/id-3741/) | 5 | 0.179 |

The app selected the first result. None of the candidates showed the intended mechanism. I changed the storyboard instructions to keep a topic-specific keyword in each search and favor objects that are likely to appear in stock footage. For this scene, I would try *solar panel wiring*. Future versions could reject the whole set and search again.

</details>

**Accuracy.** The wind turbine script says “without resistance.” A clearer explanation would be “The blades use lift to turn the rotor while keeping drag low.” The caption system preserves the script, including factual errors. My next priority is a review screen where creators can edit the narration and replace unsuitable visuals before rendering.

**Future work.** I chose Pixabay to keep media costs down. For processes that are hard to film, such as the movement of charge inside a solar cell, I would test custom diagrams. For video selection, I would compare multiple frames from each clip with the scene description. The current version only sees a thumbnail.

## 5. How to run it

<details>
<summary>Windows setup, API keys and troubleshooting</summary>

### Prerequisites

- Python 3.11 or 3.12 is recommended. The commands below use Windows PowerShell.
- Install [FFmpeg](https://ffmpeg.org/download.html) with FFprobe, the `libx264` encoder and the `ass` subtitle filter. Add its `bin` directory to PATH. For Chinese subtitles, install a font with Traditional Chinese characters such as Microsoft JhengHei.
- Get a [Gemini API key](https://aistudio.google.com/apikey) for the storyboard and a [Pixabay API key](https://pixabay.com/api/docs/) for stock media. Edge TTS still requires internet access. It only replaces the speech generation step.
- A CPU is sufficient. Whisper uses CPU INT8. CLIP uses CUDA when available and otherwise runs on the CPU.

### Installation

Download and extract this repository or clone it. Open PowerShell in the folder containing `reel_app.py` and run the following commands.

```powershell
ffmpeg -version
ffprobe -version
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If you already have a local `.env`, keep it. For a new installation, create one from the blank template.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
notepad .env
```

Fill in `GEMINI_API_KEY` and `PIXABAY_API_KEY`, save the file and close the editor. Leave `GEMINI_FALLBACK_MODEL` blank unless you have access to an alternative text model. Keep real keys out of Git and screenshots.

```powershell
.\.venv\Scripts\python.exe reel_app.py
```

Open the local address printed in the terminal, usually `http://127.0.0.1:7860`. Try **How do wind turbines work?** with **English** and **Edge TTS**. After generation, play the preview with sound and check whether the highlighted words follow the voice.

### Output and troubleshooting

Each request creates a timestamped folder under `output/`. Compare `clip_rankings.json` with `media_selection.json` to see which candidate won and whether it was used. Successful runs include `reel.mp4`, `script.txt`, `storyboard.json`, `audio_timing.json`, `subtitles.srt`, `clip_rankings.json` and `media_selection.json`. The selection file records the creator and source URL when Pixabay supplies them.

- **Generation stops.** Check `pipeline_summary.json` for the failed stage and `pipeline.log` for the error type.
- **Gemini TTS quota reached.** Select Edge TTS. If the storyboard request failed, check the Gemini text model quota and access separately.
- **No usable visuals.** Try a more concrete topic and check the Pixabay key and connection.
- **Missing subtitles or square characters.** Check FFmpeg's subtitle support and the installed fonts.

</details>

## 6. AI tools used

I used ChatGPT to help develop and debug Python code, refine prompts, prepare the architecture diagram and draft the documentation and demo script. I tested the app with technical topics and adjusted the workflow based on the generated reels.

At runtime, the app uses pretrained models for script generation, speech synthesis, transcription and image–text matching. I did not train a custom model. The topic goes to Gemini, the script goes to the selected speech service, and search terms go to Pixabay. Whisper and CLIP run locally. Use public, non-sensitive examples.

## 7. References and credits

- [NKUST final project guide](https://github.com/dr-chenglung/term-project-guide) and the Deep Learning course exercises on speech recognition, synthesis and Gradio.
- [Google Gemini API](https://ai.google.dev/gemini-api/docs) and [speech generation](https://ai.google.dev/gemini-api/docs/speech-generation) for storyboards and optional narration.
- [edge-tts](https://github.com/rany2/edge-tts) for Microsoft Edge synthetic voices. The defaults are Jenny, Christoph and HsiaoChen.
- [Whisper](https://github.com/openai/whisper), [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and [OpenCC](https://github.com/yichen0831/opencc-python) for transcription and text alignment.
- [CLIP ViT-B/32](https://huggingface.co/openai/clip-vit-base-patch32), [Transformers](https://github.com/huggingface/transformers) and [PyTorch](https://pytorch.org/) for visual ranking.
- [Pixabay API](https://pixabay.com/api/docs/) and [content license summary](https://pixabay.com/service/license-summary/) for photos and video clips. Check each selected asset before sharing.
- [Gradio](https://www.gradio.app/) for the user interface and [FFmpeg](https://ffmpeg.org/) for video processing.
