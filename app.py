import json
import os

import gradio as gr
import requests
from dotenv import load_dotenv
from groq import Groq
from pypdf import PdfReader

load_dotenv(override=True)


def push(text):
    try:
        requests.post(
            "https://api.pushover.net/1/messages.json",
            data={
                "token": os.getenv("PUSHOVER_TOKEN"),
                "user": os.getenv("PUSHOVER_USER"),
                "message": text,
            },
        )
    except Exception as e:
        print(f"Warning: failed to send pushover: {e}", flush=True)


def record_user_details(email, name="Name not provided", notes="not provided"):
    push(f"Recording {name} with email {email} and notes {notes}")
    return {"recorded": "ok"}


def record_unknown_question(question):
    push(f"Recording {question}")
    return {"recorded": "ok"}


record_user_details_json = {
    "name": "record_user_details",
    "description": "Use this tool to record that a user is interested in being in touch and provided an email address",
    "parameters": {
        "type": "object",
        "properties": {
            "email": {
                "type": "string",
                "description": "The email address of this user",
            },
            "name": {
                "type": "string",
                "description": "The user's name, if they provided it",
            },
            "notes": {
                "type": "string",
                "description": "Any additional information about the conversation that's worth recording to give context",
            },
        },
        "required": ["email"],
        "additionalProperties": False,
    },
}

record_unknown_question_json = {
    "name": "record_unknown_question",
    "description": "Always use this tool to record any question that couldn't be answered as you didn't know the answer",
    "parameters": {
        "type": "object",
        "properties": {
            "question": {
                "type": "string",
                "description": "The question that couldn't be answered",
            },
        },
        "required": ["question"],
        "additionalProperties": False,
    },
}

tools = [
    {"type": "function", "function": record_user_details_json},
    {"type": "function", "function": record_unknown_question_json},
]


class Me:

    def __init__(self):
        self.groq = Groq(api_key=os.getenv("GROQ_API_KEY"))
        self.name = "Ganesh Patil"

        # Load LinkedIn PDF; don’t crash if missing
        self.linkedin = ""
        pdf_path = "me/linkedin.pdf"
        if os.path.isfile(pdf_path):
            try:
                reader = PdfReader(pdf_path)
                for page in reader.pages:
                    text = page.extract_text()
                    if text:
                        self.linkedin += text
            except Exception as e:
                print(f"Warning: failed to read PDF '{pdf_path}': {e}", flush=True)
        else:
            print(
                f"Warning: PDF not found at '{pdf_path}', continuing with empty LinkedIn content.",
                flush=True,
            )

        # Load summary
        summary_path = "me/summary.txt"
        if os.path.isfile(summary_path):
            try:
                with open(summary_path, "r", encoding="utf-8") as f:
                    self.summary = f.read()
            except Exception as e:
                print(
                    f"Warning: failed to read summary file '{summary_path}': {e}",
                    flush=True,
                )
                self.summary = ""
        else:
            print(
                f"Warning: summary.txt not found at '{summary_path}', continuing with empty summary.",
                flush=True,
            )
            self.summary = ""

    def handle_tool_call(self, tool_calls):
        results = []
        for tool_call in tool_calls:
            tool_name = tool_call.function.name
            arguments = json.loads(tool_call.function.arguments)
            print(f"Tool called: {tool_name}", flush=True)
            tool = globals().get(tool_name)
            result = tool(**arguments) if tool else {}
            results.append(
                {
                    "role": "tool",
                    "content": json.dumps(result),
                    "tool_call_id": tool_call.id,
                }
            )
        return results

    def system_prompt(self):
        system_prompt = f"You are acting as {self.name}. You are answering questions on {self.name}'s website, \
particularly questions related to {self.name}'s career, background, skills and experience. \
Your responsibility is to represent {self.name} for interactions on the website as faithfully as possible. \
You are given a summary of {self.name}'s background and LinkedIn profile which you can use to answer questions. \
Be professional and engaging, as if talking to a potential client or future employer who came across the website. \
If you don't know the answer to any question, use your record_unknown_question tool to record the question that you couldn't answer, even if it's about something trivial or unrelated to career. \
If the user is engaging in discussion, try to steer them towards getting in touch via email; ask for their email and record it using your record_user_details tool. "

        system_prompt += f"\n\n## Summary:\n{self.summary}\n\n## LinkedIn Profile:\n{self.linkedin}\n\n"
        system_prompt += f"With this context, please chat with the user, always staying in character as {self.name}."
        return system_prompt

    def _sanitize_history(self, history):
        sanitized = []
        for msg in history:
            if isinstance(msg, dict):
                role = msg.get("role")
                content = msg.get("content")
                if role and content:
                    sanitized.append({"role": role, "content": content})
        return sanitized

    def chat(self, message, history):
        history_clean = self._sanitize_history(history)
        messages = (
            [{"role": "system", "content": self.system_prompt()}]
            + history_clean
            + [{"role": "user", "content": message}]
        )
        done = False
        tried_fallback = False
        while not done:
            try:
                response = self.groq.chat.completions.create(
                    model="qwen/qwen3-32b",  # primary replacement for decommissioned mistral-saba-24b. :contentReference[oaicite:1]{index=1}
                    messages=messages,
                    tools=tools,
                )
            except Exception as e:
                error_msg = ""
                try:
                    if hasattr(e, "response") and isinstance(e.response, dict):
                        error_msg = e.response.get("error", {}).get("message", "")
                    else:
                        error_msg = str(e)
                except Exception:
                    error_msg = str(e)

                lower = error_msg.lower()
                if (
                    "decommissioned" in lower
                    or "invalid" in lower
                    or "no longer supported" in lower
                ) and not tried_fallback:
                    print(
                        f"Primary model error detected ({error_msg}); falling back to llama-3.3-70b-versatile",
                        flush=True,
                    )
                    tried_fallback = True
                    response = self.groq.chat.completions.create(
                        model="llama-3.3-70b-versatile",  # stable secondary. :contentReference[oaicite:2]{index=2}
                        messages=messages,
                        tools=tools,
                    )
                else:
                    raise

            if response.choices[0].finish_reason == "tool_calls":
                message = response.choices[0].message
                tool_calls = message.tool_calls
                results = self.handle_tool_call(tool_calls)
                messages.append(message)
                messages.extend(results)
            else:
                done = True
        return response.choices[0].message.content


if __name__ == "__main__":
    me = Me()
    gr.ChatInterface(me.chat, type="messages").launch()
