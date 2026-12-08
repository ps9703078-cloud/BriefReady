"""
Prateek — Python Backend Logic
BriefReady requirement extraction, classification and output generation.
Uses Python standard library only for requirement processing.
"""
import re
from datetime import datetime

VAGUE_TERMS = {
    "modern": "The visual style is subjective. Ask for references, brand guidelines or preferred examples.",
    "simple": "The expected user tasks and ease-of-use criteria are not defined. Ask which tasks must be easy.",
    "user-friendly": "The target users and usability expectations are not specified. Ask who will use it and what they need to do.",
    "asap": "ASAP is not a calendar deadline. Ask for an exact date and any milestones.",
    "quickly": "The expected delivery date and scope are not measurable. Ask for a target date.",
    "intuitive": "The expected user behaviour is unclear. Ask for examples or key user journeys.",
    "attractive": "Visual preferences are subjective. Ask for references, colours or brand rules.",
    "best": "The success criteria are not stated. Ask what outcome or measurable standard matters.",
    "etc": "The list may be incomplete. Ask the client to name all required items."
}

QUESTION_TEMPLATES = {
    "page": ("P1", "Which pages should the website include? Please list their names."),
    "deadline": ("P1", "What is the exact target launch date?"),
    "content": ("P2", "Who will provide the website text, images and other content?"),
    "approval": ("P2", "Who will review and approve the finished work?"),
    "acceptance": ("P1", "What conditions must be met for the project to be considered complete?"),
    "contact": ("P2", "What information should the contact form collect, and where should submissions go?"),
    "design": ("P3", "Can you share design examples or brand guidelines for the preferred look?"),
    "features": ("P1", "Which specific features and user actions are required?")
}

def clean_request(raw):
    return raw.strip()

def extract_requirements(request):
    """Extract only simple, explicit patterns; never infer unmentioned facts."""
    text = request
    lower = text.lower()
    items = []

    # Deliverable and feature phrase extraction
    patterns = [
        (r'\b(home page|homepage)\b', "Home page", "Deliverable"),
        (r'\b(about page)\b', "About page", "Deliverable"),
        (r'\b(services page)\b', "Services page", "Deliverable"),
        (r'\b(contact page)\b', "Contact page", "Deliverable"),
        (r'\b(contact form|contact option)\b', "Contact form / contact option", "Feature"),
        (r'\b(login|sign[- ]?in)\b', "Login functionality", "Feature"),
        (r'\b(search)\b', "Search functionality", "Feature"),
        (r'\b(payment|checkout)\b', "Payment / checkout functionality", "Feature"),
        (r'\b(blog)\b', "Blog section", "Deliverable"),
        (r'\b(booking|appointment)\b', "Booking functionality", "Feature"),
        (r'\b(dashboard)\b', "Dashboard", "Deliverable"),
        (r'\b(mobile responsive|responsive)\b', "Responsive layout", "Constraint"),
    ]
    seen = set()
    for pattern, label, kind in patterns:
        match = re.search(pattern, lower)
        if match and label not in seen:
            items.append({"item": label, "kind": kind, "phrase": text[match.start():match.end()]})
            seen.add(label)

    # Date / deadline extraction (retain exact phrase)
    date_patterns = [
        r'\b(?:by|before|on|deadline(?: is)?|launch(?: by| on)?)\s+\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\b',
        r'\b(?:by|before|on|deadline(?: is)?|launch(?: by| on)?)\s+[A-Za-z]+\s+\d{1,2}(?:,?\s+\d{4})?\b',
        r'\b(?:by|before|on)\s+\d{4}-\d{2}-\d{2}\b'
    ]
    for pat in date_patterns:
        m = re.search(pat, text, re.I)
        if m:
            items.append({"item": "Deadline / date", "kind": "Date", "phrase": m.group(0)})
            break

    # Responsibility phrases
    responsibility = re.search(
        r'\b(?:client|customer|team|we|you)\s+(?:will|must|should|to)\s+(?:provide|supply|write|create|approve|send|deliver)[^.!?\n]*',
        text, re.I)
    if responsibility:
        items.append({"item": "Responsibility", "kind": "Responsibility", "phrase": responsibility.group(0).strip()})

    # Explicit constraints
    for m in re.finditer(r'\b(?:must|only|maximum|min(?:imum)?|within|under|at least)\b[^.!?\n]*', text, re.I):
        phrase = m.group(0).strip()
        if phrase and not any(x["phrase"] == phrase for x in items):
            items.append({"item": "Constraint", "kind": "Constraint", "phrase": phrase})

    return items

def classify(request, extracted):
    lower = request.lower()
    rows = []
    # Explicit extracted items are confirmed, with exact source phrase.
    for item in extracted:
        rows.append({
            "status": "Confirmed",
            "item": item["item"],
            "phrase": item["phrase"],
            "note": f'{item["kind"]} is explicitly mentioned.'
        })

    # Mentioned but underspecified phrases.
    unclear_patterns = [
        (r'\bmain pages?\b', "Main pages", "The page names and total page count are not specified."),
        (r'\bsimple(?: to use)?\b', "Usability", "The expected user tasks or usability criteria are unclear."),
        (r'\bmodern\b', "Visual style", "The preferred visual direction is not defined."),
        (r'\bASAP\b|\bquickly\b', "Schedule", "An exact date or milestone is not provided."),
        (r'\buser[- ]friendly\b', "User experience", "The target users and expected behaviour need clarification."),
        (r'\bintuitive\b', "User experience", "The expected user journey is not explained."),
        (r'\b[a-z ]+\s+website\b', "Website scope", "The type of website is mentioned, but its full scope may be unclear.")
    ]
    for pat, label, note in unclear_patterns:
        m = re.search(pat, request, re.I)
        if m and not any(r["item"] == label for r in rows):
            rows.append({"status":"Unclear","item":label,"phrase":m.group(0),"note":note})

    # Missing decisions are deliberately listed as not stated, never asserted as requirements.
    missing_candidates = [
        ("Page count", r'\b\d+\s+pages?\b'),
        ("Content owner", r'\b(client|team|we|you)\s+(will|must|should)\s+(provide|supply|write)\b'),
        ("Approval process", r'\b(approve|approval|sign[- ]?off)\b'),
        ("Acceptance criteria", r'\b(definition of done|acceptance criteria|considered complete)\b'),
        ("Target audience", r'\b(for|targeting)\s+(customers|users|students|employees)\b')
    ]
    for label, pattern in missing_candidates:
        if not re.search(pattern, request, re.I):
            rows.append({"status":"Missing","item":label,"phrase":"Not stated in the request","note":f"{label} needs client confirmation."})
    return rows

def detect_vague(request):
    found = []
    for term, explanation in VAGUE_TERMS.items():
        m = re.search(r'\b' + re.escape(term) + r'\b', request, re.I)
        if m:
            found.append({"term":m.group(0), "phrase":m.group(0), "reason":explanation})
    return found

def generate_questions(rows, vague):
    questions = []
    items = " ".join(r["item"].lower() for r in rows)
    for key, (priority, question) in QUESTION_TEMPLATES.items():
        should_add = (
            (key == "page" and ("main page" in items or "page count" in items)) or
            (key == "deadline" and ("schedule" in items or "deadline" in items)) or
            (key == "content" and "content owner" in items) or
            (key == "approval" and "approval process" in items) or
            (key == "acceptance" and "acceptance criteria" in items) or
            (key == "contact" and ("contact" in items)) or
            (key == "design" and any(v["term"].lower() in ("modern","attractive") for v in vague)) or
            (key == "features" and "website scope" in items)
        )
        if should_add:
            questions.append({"priority":priority, "question":question})
    # Stable priority ordering
    order = {"P1": 0, "P2": 1, "P3": 2}
    questions.sort(key=lambda q: order[q["priority"]])
    return questions

def build_result(raw):
    request = clean_request(raw)
    if not request:
        raise ValueError("Please paste a project request before reviewing.")
    extracted = extract_requirements(request)
    classifications = classify(request, extracted)
    vague = detect_vague(request)
    questions = generate_questions(classifications, vague)

    confirmed = [r for r in classifications if r["status"] == "Confirmed"]
    brief_fields = [
        ("Project request", request),
        ("Confirmed deliverables and features", "; ".join(r["item"] for r in confirmed) or "To be confirmed"),
        ("Dates and constraints", "; ".join(r["phrase"] for r in confirmed if r["item"] in ("Deadline / date","Constraint")) or "To be confirmed"),
        ("Responsibilities", "; ".join(r["phrase"] for r in confirmed if r["item"] == "Responsibility") or "To be confirmed"),
        ("Page count", "To be confirmed"),
        ("Content owner", "To be confirmed"),
        ("Acceptance criteria", "To be confirmed")
    ]
    checklist = []
    for item in extracted:
        if item["kind"] in ("Deliverable","Feature"):
            checklist.append({"label":item["item"],"status":"Confirmed"})
    for label in ("Content supplied","Page list approved","Acceptance criteria agreed"):
        checklist.append({"label":label,"status":"To be confirmed"})

    return {
        "original": request,
        "extracted": extracted,
        "classifications": classifications,
        "vague": vague,
        "brief": brief_fields,
        "checklist": checklist,
        "questions": questions
    }
