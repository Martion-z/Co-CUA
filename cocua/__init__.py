"""Co-CUA public evaluation harness.

The harness owns environment lifecycle and official scoring only. All task
decision-making runs in a private Co-CUA service reached over HTTP; this
package contains no prompts, planner logic, or model orchestration.
"""

__version__ = "0.1.0"