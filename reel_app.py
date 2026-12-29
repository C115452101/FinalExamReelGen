"""Desktop-first local Gradio studio for FinalExamReelGen."""

import json
import logging
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from queue import Empty, Queue
from pathlib import Path

import gradio as gr

from pipeline import run_pipeline
from tts_generator import VOICES, choices_for_engine


CSS = """
body {margin: 0;}
.gradio-container {
    max-width: 1440px !important;
    width: 100% !important;
    padding: 30px clamp(16px, 4vw, 56px) !important;
    margin: 0 auto !important;
    box-sizing: border-box;
    --body-background-fill: #0d1421;
    --body-text-color: #eaf0f8;
    --body-text-color-subdued: #a3afc0;
    --background-fill-primary: #111c2e;
    --background-fill-secondary: #162337;
    --block-background-fill: #111c2e;
    --block-border-color: #29374b;
    --border-color-primary: #29374b;
    --input-background-fill: #17253a;
    --input-border-color: #33435a;
    --input-text-color: #eef4fb;
    --input-placeholder-color: #8b9bb0;
    background: #0d1421 !important;
    color: #eaf0f8 !important;
    color-scheme: dark;
}
#studio-header {padding: 0 0 18px !important; border: 0 !important;}
.studio-kicker {color: #85cbd8; font-size: 12px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; margin-bottom: 7px;}
.studio-title {font-size: clamp(28px, 3vw, 43px); color: #f2f6fc; line-height: 1.1; font-weight: 750; letter-spacing: -.045em; margin: 0;}
.studio-subtitle {color: #a6b5c8; font-size: 14px; margin: 9px 0 0;}
#studio-workspace {
    display: grid !important;
    grid-template-columns: minmax(285px, 0.85fr) minmax(360px, 1.5fr);
    align-items: start;
    gap: 22px !important;
}
.studio-panel {
    min-width: 0 !important;
    background: #111c2e !important;
    border: 1px solid #29384e !important;
    border-radius: 20px !important;
    padding: clamp(14px, 2vw, 24px) !important;
    box-shadow: 0 10px 40px #00000022;
    gap: 14px !important;
}
.studio-section h2 {font-size: 20px; font-weight: 700; letter-spacing: -.025em; margin: 0 0 3px; color: #eef4fc;}
.studio-section p {font-size: 13px; color: #a6b5c8; margin: 0;}
.field-label p {margin: 0 !important; color: #c7d3e3 !important; font-size: 13px !important; font-weight: 650;}
#topic-input textarea, #narration-output textarea {
    background: #17253a !important;
    color: #eef4fb !important;
    border: 1px solid #33435a !important;
    border-radius: 10px !important;
    padding: 12px !important;
    line-height: 1.5 !important;
}
#topic-input textarea:focus {outline: 2px solid #59c5d9; outline-offset: -1px;}
#engine-input, #language-input, #voice-input {border-radius: 10px;}
#research-input {padding: 9px 0 !important;}
#export-spec {font-size: 12px; color: #a9bacd; padding: 10px 0 0; border-top: 1px solid #29384e;}
#generate-button {
    min-height: 46px !important;
    border: 0 !important;
    border-radius: 10px !important;
    background: #5fd1cb !important;
    color: #10272b !important;
    font-weight: 750 !important;
}
#generate-button:hover:not(:disabled) {background: #8de5df !important;}
#generate-button:disabled {opacity: .55;}
#studio-status {
    background: #17253a !important;
    border: 1px solid #2b3b50 !important;
    border-radius: 10px;
    padding: 10px 12px !important;
    font-size: 13px;
    line-height: 1.5;
    color: #b9c9dc;
}
#studio-status p {margin: 0;}
#preview-header {align-items: center !important;}
#download-reel {max-width: 150px; min-height: 36px; border-radius: 8px;}
#video-stage, #reel-preview {
    background: #080f1a !important;
    border: 1px solid #253349 !important;
    border-radius: 14px !important;
    overflow: hidden !important;
    min-width: 0 !important;
}
.preview-empty {
    height: clamp(240px, 39vh, 380px);
    display: flex;
    flex-direction: column;
    justify-content: center;
    align-items: center;
    gap: 10px;
    text-align: center;
    background: radial-gradient(ellipse at 50% 40%, #1a2a3e, #080f1a 72%);
    padding: 18px;
    box-sizing: border-box;
}
.preview-icon {
    display: grid;
    place-items: center;
    width: 52px;
    height: 52px;
    border: 1px solid #3a566a;
    border-radius: 50%;
    background: #1b3343;
    color: #9ed9e3;
    font-size: 19px;
}
.preview-empty strong {font-size: 16px; color: #e6eef8;}
.preview-empty p {font-size: 13px; color: #9caec2; margin: 0; max-width: 290px;}
#reel-preview video {object-fit: contain !important; background: #080f1a !important;}
#terminal-panel {margin-top: 20px !important;}
#live-terminal textarea {
    background: #080f1a !important;
    color: #b8e4ce !important;
    font-family: Consolas, Monaco, monospace !important;
    font-size: 12px !important;
    line-height: 1.55 !important;
    border: 1px solid #29384e !important;
    border-radius: 10px !important;
    padding: 12px !important;
    white-space: pre-wrap !important;
    overflow-y: auto !important;
}
#narration-panel {border: 1px solid #29384e !important; border-radius: 12px !important;}
@media (max-width: 760px) {
    #studio-workspace {grid-template-columns: minmax(0, 1fr); gap: 16px !important;}
    .gradio-container {padding: 20px 14px !important;}
    .studio-panel {padding: 16px !important;}
}
"""


def preview_placeholder(title="Your reel will appear here", description="Enter a topic and generate a reel to preview it."):
    # Only called with fixed UI strings, never with user-supplied HTML.
    return (
        '<div class="preview-empty">'
        '<div class="preview-icon" aria-hidden="true">▶</div>'
        f'<strong>{title}</strong><p>{description}</p>'
        '</div>'
    )


def update_voices(language, engine="edge"):
    choices, default = choices_for_engine(language, engine)
    return gr.Dropdown(
        choices=choices,
        value=default,
        label="Narrator voice",
        show_label=False,
        container=False,
    )


def empty_state(message, title="Your reel will appear here", description="Enter a topic and generate a reel to preview it.", busy=False):
    return (
        gr.Video(value=None, visible=False),
        gr.HTML(value=preview_placeholder(title, description), visible=True),
        gr.DownloadButton(value=None, interactive=False),
        "",
        message,
        gr.Button(value="Generating..." if busy else "Generate reel", interactive=not busy),
    )


class LiveLogHandler(logging.Handler):
    """Send pipeline log records to the current Gradio generator."""

    reel_ui_handler = True

    def __init__(self, records):
        super().__init__(level=logging.INFO)
        self.records = records
        self.setFormatter(logging.Formatter(
            "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        ))

    def emit(self, record):
        try:
            self.records.put_nowait(self.format(record))
        except Exception:
            self.handleError(record)


def generate_reel(topic, language, voice, use_research, engine="edge"):
    topic = (topic or "").strip()
    if not topic:
        yield (*empty_state("Please enter a topic."), "")
        return

    if language not in VOICES or engine not in ("edge", "gemini"):
        yield (*empty_state("Please select a valid language and speech engine."), "")
        return
    choices, _ = choices_for_engine(language, engine)
    if voice not in choices:
        yield (*empty_state("Please select a voice for the chosen speech engine."), "")
        return

    yield (*empty_state(
        "**Generating reel** — follow the live terminal below.",
        "Generating your reel",
        "This may take a few minutes.",
        busy=True,
    ), "Starting pipeline...")

    records = Queue()
    lines = deque(maxlen=600)
    handler = LiveLogHandler(records)
    pipeline_logger = logging.getLogger("FinalExamReelGen")
    pipeline_logger.addHandler(handler)

    def drain_logs(timeout=0):
        try:
            lines.append(records.get(timeout=timeout))
        except Empty:
            return False
        while True:
            try:
                lines.append(records.get_nowait())
            except Empty:
                return True

    try:
        # The blocking pipeline runs in a worker; Gradio streams logs while it runs.
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(
                run_pipeline,
                topic=topic,
                language=language,
                duration=30,
                voice=voice,
                use_research=bool(use_research),
            )
            while not future.done():
                if drain_logs(timeout=0.25):
                    yield (gr.skip(), gr.skip(), gr.skip(), gr.skip(),
                           gr.skip(), gr.skip(), "\n".join(lines))

            drain_logs()
            project_folder, video_path = future.result()

        project_folder = Path(project_folder)
        video_path = Path(video_path).resolve()
        if not video_path.is_file():
            raise FileNotFoundError("Output video was not created.")

        script_path = project_folder / "script.txt"
        script = script_path.read_text(encoding="utf-8") if script_path.is_file() else ""

        summary_path = project_folder / "pipeline_summary.json"
        summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.is_file() else {}

        details = ["**Reel generated successfully.**"]
        if "actual_duration" in summary:
            details.append(f"Duration: {summary['actual_duration']:.1f} s")
        if "processing_time_seconds" in summary:
            details.append(f"Generation time: {summary['processing_time_seconds']:.1f} s")
        if "number_of_scenes" in summary:
            details.append(f"Scenes: {summary['number_of_scenes']}")
        if "number_of_sources" in summary:
            details.append(f"Research sources: {summary['number_of_sources']}")

        yield (
            gr.Video(value=str(video_path), visible=True),
            gr.HTML(visible=False),
            gr.DownloadButton(value=str(video_path), interactive=True),
            script,
            "  \n".join(details),
            gr.Button(value="Generate reel", interactive=True),
            "\n".join(lines),
        )

    except Exception as error:
        drain_logs()
        lines.append(f"ERROR | Generation failed: {type(error).__name__}. See pipeline.log for details.")
        yield (*empty_state(
            f"**Generation failed ({type(error).__name__}).** Check the live terminal and pipeline.log.",
            "Generation unsuccessful",
            "Check the status and try again.",
        ), "\n".join(lines))
    finally:
        pipeline_logger.removeHandler(handler)
        handler.close()


def build_app():
    with gr.Blocks(title="FinalExamReelGen", fill_width=True, analytics_enabled=False) as app:
        gr.HTML(
            '<h1 class="studio-title">FinalExamReelGen</h1>'
            '<p class="studio-subtitle">Create educational reels from any topic.</p>',
            elem_id="studio-header",
        )

        with gr.Row(equal_height=False, elem_id="studio-workspace"):
            with gr.Column(scale=5, min_width=0, elem_classes=["studio-panel"], elem_id="studio-controls"):
                gr.HTML('<div class="studio-section"><h2>Create a reel</h2></div>')

                gr.Markdown("Topic or question", elem_classes=["field-label"])
                topic = gr.Textbox(
                    label="Topic or question", show_label=False, container=False,
                    placeholder="Why do modern wind turbines have three blades?",
                    lines=3, elem_id="topic-input",
                )

                gr.Markdown("Speech engine", elem_classes=["field-label"])
                engine = gr.Dropdown(
                    label="Speech engine", show_label=False, container=False,
                    choices=[("Edge TTS — testing", "edge"), ("Gemini TTS — natural voice", "gemini")],
                    value="edge", elem_id="engine-input",
                )

                with gr.Row():
                    with gr.Column(min_width=120):
                        gr.Markdown("Language", elem_classes=["field-label"])
                        language = gr.Dropdown(
                            label="Language", show_label=False, container=False,
                            choices=[("English", "en"), ("German", "de"), ("Traditional Chinese (Taiwan)", "zh-TW")],
                            value="en", elem_id="language-input",
                        )
                    with gr.Column(min_width=120):
                        gr.Markdown("Narrator voice", elem_classes=["field-label"])
                        voice = gr.Dropdown(
                            label="Narrator voice", show_label=False, container=False,
                            choices=choices_for_engine("en", "edge")[0], value=VOICES["en"], elem_id="voice-input",
                        )

                research = gr.Checkbox(
                    value=False,
                    visible=False,
                )
                gr.HTML('<div id="export-spec">30 sec target &nbsp; · &nbsp; 9:16 vertical MP4</div>')
                generate = gr.Button("Generate reel", variant="primary", elem_id="generate-button")
                status = gr.Markdown("Ready to generate.", elem_id="studio-status")

            with gr.Column(scale=8, min_width=0, elem_classes=["studio-panel"], elem_id="studio-result"):
                with gr.Row(elem_id="preview-header"):
                    gr.HTML('<div class="studio-section"><h2>Preview</h2></div>')
                    download = gr.DownloadButton(
                        "Download MP4", value=None, interactive=False,
                        size="sm", scale=0, min_width=130, elem_id="download-reel",
                    )
                placeholder = gr.HTML(preview_placeholder(), elem_id="video-stage")
                preview = gr.Video(
                    label="Generated reel", show_label=False, container=False,
                    height="clamp(240px, 39vh, 380px)", width="100%",
                    interactive=False, visible=False, elem_id="reel-preview",
                )
                with gr.Accordion("Generated narration", open=False, elem_id="narration-panel"):
                    script = gr.Textbox(
                        label="Speaker text", show_label=False, container=False,
                        lines=7, interactive=False, elem_id="narration-output",
                    )

        with gr.Column(elem_classes=["studio-panel"], elem_id="terminal-panel"):
            gr.HTML('<div class="studio-section"><h2>Live terminal</h2>'
                    '<p>Pipeline log messages appear here during generation.</p></div>')
            terminal = gr.Textbox(
                value="Ready. Generate a reel to see the pipeline logs.",
                label="Pipeline log", show_label=False, container=False,
                lines=14, max_lines=14, autoscroll=True, interactive=False,
                elem_id="live-terminal",
            )

        language.change(update_voices, inputs=[language, engine], outputs=voice, queue=False)
        engine.change(update_voices, inputs=[language, engine], outputs=voice, queue=False)
        generate.click(
            generate_reel,
            inputs=[topic, language, voice, research, engine],
            outputs=[preview, placeholder, download, script, status, generate, terminal],
            concurrency_limit=1,
        )

    return app


if __name__ == "__main__":
    app = build_app()
    app.queue(max_size=1, default_concurrency_limit=1, api_open=False)
    app.launch(
        server_name="127.0.0.1",
        share=False,
        inbrowser=True,
        theme=gr.themes.Base(primary_hue="teal", neutral_hue="slate"),
        css=CSS,
    )
