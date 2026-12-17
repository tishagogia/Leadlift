"""Five fake leads (synthetic only: invented people, example.com emails)."""

LEADS: list[dict] = [
    {
        "id": "lead-1", "first_name": "Ada", "last_name": "Testwell",
        "email": "ada.testwell@example.com", "company": "Northwind Analytics (fictional)",
        "job_title": "Head of Revenue Operations", "source": "demo request form",
        "lifecycle_stage": "lead", "note": "Asked about HubSpot integration timelines.",
    },
    {
        "id": "lead-2", "first_name": "Ben", "last_name": "Sample",
        "email": "ben.sample@example.com", "company": "Contoso Logistics (fictional)",
        "job_title": "", "source": "pricing page newsletter signup",
        "lifecycle_stage": "subscriber", "note": "No job title given.",
    },
    {
        "id": "lead-3", "first_name": "Chen", "last_name": "Placeholder",
        "email": "chen.placeholder@example.com", "company": "Fabrikam Health (fictional)",
        "job_title": "VP Sales", "source": "webinar attendee",
        "lifecycle_stage": "marketingqualifiedlead", "note": "Stayed for the whole Q&A.",
    },
    {
        "id": "lead-4", "first_name": "Dana", "last_name": "Mockridge",
        "email": "dana.mockridge@example.com", "company": "Tailspin Toys (fictional)",
        "job_title": "Marketing Intern", "source": "ebook download",
        "lifecycle_stage": "lead", "note": "Student email domain on a second form fill.",
    },
    {
        "id": "lead-5", "first_name": "Eli", "last_name": "Fakesson",
        "email": "eli.fakesson@example.com", "company": "Wide World Importers (fictional)",
        "job_title": "CTO", "source": "contact sales form",
        "lifecycle_stage": "lead", "note": "Wrote: 'need a call this week about 200 seats'.",
    },
]
