SiteGuard web console screenshots (taken with a headless Chromium browser, 1x pixel density).

Name pattern: <screen>-<theme>-<width>x<height>.png
  screens: overview, incidents, drawer (incident detail), zones, reports, settings
  themes:  dark, light      sizes: 1920x1080 (wall screen), 1366x768 (laptop), 390x844 (phone)
State screenshots:
  state-empty-detector-stopped-*   empty database and main.py not running
  state-empty-incidents-*          incidents screen with no data
  state-server-down-*              the console server stopped while the page was open
  state-5000-incidents-*           incidents screen with 5,000 incidents in the database
styleguide-1600.png                every component in both themes (http://localhost:8000/styleguide)

The incidents in these pictures are SAMPLE data from scripts/fake_data.py (marked "Sample" in the
console) plus a few real alerts from main.py running on videos/synthetic.mp4 (coloured boxes as
workers, scripts/make_test_video.py) with a stand-in detector. They are not from a real site.
