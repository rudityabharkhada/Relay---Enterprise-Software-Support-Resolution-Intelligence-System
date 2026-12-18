"""Shared reference labels for the Relay documentation evaluation dataset."""
DOCS = [
 ("How do I configure OAuth?", "API Integration"),("What does HTTP 401 mean?","API"),("How do I handle error 429?","API"),
 ("Describe rate limiting headers","API"),("How do I rotate API keys?","API"),("Which authentication methods are supported?","API"),
 ("Explain installation prerequisites","Product"),("Which database is required for installation?","Product"),("Explain environment prerequisites","Product"),
 ("What are the caching recommendations?","Performance"),("What are the latency targets?","Performance"),("How do I measure throughput?","Performance"),
 ("Explain response time commitments","SLA"),("What is root cause analysis?","ITIL"),("What is the patch timeline?","Security")]

# Relevant manuals and independently checkable content criteria for each golden documentation question.
A="API Integration Authentication Guide"
E="API Error Codes Troubleshooting Handbook"
P="Product Installation Setup Guide"
S="Security Vulnerability Response Policy"
F="Performance Scalability Guide"
L="SLA Support Operation Policy"
I="ITIL Incident Management Summary"
LABELS=[
 ([A],r"authorization code|redirect|access token"),
 ([A,E],r"invalid.*key|missing auth|expired.*token|unauthorized"),
 ([A,E],r"retry.after|backoff|back.off"),
 ([A,E],r"x.ratelimit|retry.after"),
 ([A],r"90 days|rotate.*regular"),
 ([A],r"oauth.*jwt|api key.*oauth"),
 ([P],r"4 cores|8 gb|postgresql|ubuntu"),
 ([P],r"postgresql"),
 ([P],r"4 cores|8 gb|ubuntu|docker"),
 ([F],r"etag|cache.control|requests.cache"),
 ([F],r"p95.*ms|150ms|250ms"),
 ([F],r"req/second|requests per second|requests/sec"),
 ([L],r"15 min|4 hours"),
 ([I,S],r"5 whys|fishbone|contributing factors"),
 ([S],r"8 hours|36 hours|30 days")]
