import gradio as gr

from compare import CompareInput, compare, list_models_available, generate_session_id

MODELS = list_models_available()
MAX_MODELS = 4

def show_boxes(models: list[str]):
    """Show one labeled, empty box for each selected model"""
    updates = []
    for i in range(MAX_MODELS):
        if i < len(models):
            updates.append(gr.update(label=models[i], value="", visible=True))
        else:
            updates.append(gr.update(value="", visible=False))
    return updates

async def submit(session_id:str, models:list[str], prompt: str):
    """Runs when the submit button is clicked."""
    if not models:
        raise gr.Error("No models selected")
    if not prompt.strip():
        raise gr.Error("Please enter a prompt before submitting...")

    responses = await compare(CompareInput(models=models, prompt=prompt, session_id=session_id))
    responses += [""] * (MAX_MODELS - len(responses))

    return [gr.update(value=response) for response in responses]

with gr.Blocks(title= "Compare Results") as demo:
    session_id_gr = gr.State(generate_session_id())
    gr.Markdown("Compare Results")

    model_picker = gr.Dropdown(
        choices=MODELS,
        multiselect=True,
        max_choices=MAX_MODELS,
        label="Select models for comparison",
    )

    prompt_text_box = gr.Textbox(label="Enter the prompt for comparison...",lines=2)
    button = gr.Button("Submit", variant="primary")

    with gr.Row():
        output_boxes = [
            gr.Textbox(lines=12, visible=False) for _ in range(MAX_MODELS)
        ]

    model_picker.change(fn=show_boxes, inputs=model_picker, outputs=output_boxes)
    button.click(fn=submit, inputs=[session_id_gr, model_picker, prompt_text_box], outputs=output_boxes)

if __name__ == "__main__":
    demo.launch()