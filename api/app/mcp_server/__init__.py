"""KSE Courses MCP: Claude reads the courses a student is enrolled in, through our platform.

Claude never reaches Moodle through this server. It reads what the course's teachers saved on
the platform (the plan, syllabus, reading files and published lecture notes), only for courses
a teacher opened to students. See docs/dev/mcp.md.
"""
