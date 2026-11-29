# Private download-server folder index

The LMS can read an HTML directory listing, or this authenticated JSON endpoint.
The endpoint is useful when `public_html` serves an empty page or WordPress index.
It lists one folder per request; the LMS loads children only when expanded.
It does not change the root index page, files, or web-server directory-list settings.

## Install on the download host (PHP 8.1 or newer)

1. Copy `academy-index.php` into the download domain's `public_html` directory.
2. Generate a random token of at least 32 characters (48 or more recommended).
   Store only that token in `.academy-index-token` **beside** `public_html`, outside
   the web document root. Restrict the token file to the PHP account (for example,
   mode 0600 when PHP runs as the owning account). Never put the token in a URL,
   browser bundle, Git, or a publicly accessible configuration file.
3. Ensure PHP receives the `Authorization` header. Configure forwarding through
   the hosting panel if its PHP handler strips that header. An unauthenticated
   visit to the endpoint must return 403. Do not remove token validation.
4. In the application's runtime environment, set:

   ```dotenv
   DOWNLOAD_SERVER_URL=https://dl.mrmahmoodi.com/
   DOWNLOAD_SERVER_INDEX_URL=https://dl.mrmahmoodi.com/academy-index.php
   DOWNLOAD_SERVER_INDEX_TOKEN=<the same token>
   ```

5. Restart the application service to load the environment, then click
   **بازخوانی درخت** in Download Server Folders. Expand `public_html`, `10k`,
   and a nested folder; preview a file and add it to the library.

`public_html/10k/` maps to the public URL `/10k/`. Do not append `public_html`
to `DOWNLOAD_SERVER_URL`. The endpoint must use the configured HTTPS host and
base path. Certificate validation stays enabled. Redirects from the private
endpoint are rejected to protect the bearer token.

The endpoint includes readable directories and supported educational/archive files.
It excludes dotfiles, PHP/configuration files, symbolic links and paths outside the
root. It is read-only and returns no absolute filesystem paths. Root and nested
empty folders return successful empty lists. Authentication, traversal, invalid
JSON, denied folders and network failures produce actionable errors in the LMS.
A per-directory 2 MB limit prevents unbounded inventory responses. Organize unusually
large directories into subfolders; the UI progressively reveals 50 entries at a time.

No hosting credentials were supplied for this task. This installation must be
performed by someone with access to the download domain's hosting panel or SSH.
