# Online courses

Enable `courses` in the deployment's `commerce.industries` and include `download` in its fulfillment list. Use the same profile to build Next.js and start the API and worker. The `online-courses` preset includes a sample Persian course with a preview, a lesson quiz and a final assessment. Keep each merchant's media, credentials, database and backups isolated.

## Set up a course

1. In **کالاها**, create the product and a download variant with a whole-rial price. Leave the file bundle empty. The variant remains the purchase ID. Use a separate variant for an ordinary file bundle.
2. Open **دوره‌های آموزشی**. Select the download variant and write the course title and instructor profile. Enter the access term in days or use zero for lifetime access.
3. Add chapters and lessons. Use the shared private file uploader for video, WebVTT captions and downloadable worksheets. Enter video duration in seconds. Mark a lesson for free preview to expose its text and video while the course is published. Downloadable resources and quizzes require enrollment.
4. Add multiple-choice lesson quizzes and a final assessment where needed. Choose a correct answer and passing percentage. Publish the course and make its product and variant active. Check the curriculum and checkout on the storefront before accepting payments.
5. Moderate student questions and reviews from the course panel. Published answers are visible to other students. Published reviews appear on the product page. Catalog staff can edit the curriculum and moderate feedback. Catalog and orders permissions together let staff pause or restore payment-backed enrollment.

## Purchase and access

- The shared cart quotes the course in whole rials using the existing Zarinpal eligibility checks. Course purchases require a registered buyer. The order line retains the course ID and access term when checkout reserves it.
- The library at **دوره‌های من** checks for a verified, delivered, non-refunded line owned by the buyer. A pending transfer grants no access. Each paid line starts its term when delivered. A lifetime purchase or another valid paid line can retain access after a different line expires or is refunded.
- The learning page saves playback position and lesson completion. Students can complete lessons with quizzes after passing their quiz. The server grades submissions without exposing answer keys and limits attempts per day. Once all lessons and any final assessment are complete, the student can issue and print a numbered certificate or save it as a PDF in the browser.
- Unpublishing or disabling new course sales preserves existing paid enrollment. Curriculum edits apply to students using the existing course. Keep lesson IDs stable when correcting content. Purchase a new variant for a substantially different curriculum you intend to maintain separately. A documented refund revokes the associated enrollment and protected access.

## Hosting and access protection

Use the [private storage guide](digital-goods.md) for deployment settings and backups. The application serves byte ranges from privately stored MP4 and WebM files through the same-origin API. For broad browser support, encode MP4 with H.264 video and AAC audio, optimize the file for progressive playback and test it on local mobile connections. Upload captions as WebVTT. Private files are authorized on each request. The application does not transcode video, package adaptive streams or include a DRM license service.

Review network throughput, concurrency and storage egress with the merchant. Large libraries need reliable object storage, separate backup of media bytes and an application delivery path sized for concurrent learners. An uninterrupted authorized stream can finish after a refund. Viewers can retain bytes already received, and authorized access cannot prevent screen recording or copying.

## Upgrade and verification

The `phase5_courses` migration adds dedicated course and student tables plus a nullable order-line reference. It leaves historical line identities and payments intact. Back up the database and storage before upgrading. Restore the matching backup if a populated course installation must roll back. Rehearse a preview, simulated Zarinpal checkout, enrollment, private video seek, certificate and refund with disposable data. API regression coverage uses an HTTP transport mock for Zarinpal v4 request and verify calls. A merchant terminal and production video throughput need separate acceptance checks.
