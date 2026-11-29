"""Storyboard (Writer · Artist · image engine): in development, opt-in.

The package __init__ registers these nodes and routes only when the environment variable IM_DEV=1 is set
before ComfyUI starts. The matching frontend lives in web/development/ and stays inert without the nodes.
"""
