# A stand-in for claude-sandbox-host:<NAME>: a dependencies-only image (here only a marker file), the
# code being bind-mounted from the checkout in A'. Its base is pinned by digest and already present,
# so the build pulls nothing.
FROM python@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
RUN echo "built through the broker's image.build" > /built && python3 --version >> /built
