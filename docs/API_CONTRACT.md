# Oru Cup — API Contract (Stage 1)

Base URL:
- **Local dev:** `http://localhost:8000`
- **AWS API Gateway:** `<ApiUrl>` output from `sam deploy`

All responses are JSON (`Content-Type: application/json`) with CORS enabled (`*`).

---

## Auth / User Identity
For Stage 1 (and demo fallback if Cognito SMS is delayed), pass the user ID via header or JSON body:
- Header: `X-User-Id: <userId>` (or Cognito JWT `sub` / `phone_number` when Cognito authorizer is attached)

### 1. Login / Register Resident
`POST /users/login`

Creates the resident with **3 cups** if they don't exist yet, or returns their existing profile.

**Request:**
```json
{
  "phone": "+919876543210",
  "name": "Lakshmi Paati",
  "flat": "A-102"
}
```

**Response (`200 OK` / `201 Created`):**
```json
{
  "user": {
    "userId": "+919876543210",
    "name": "Lakshmi Paati",
    "flat": "A-102",
    "phone": "+919876543210",
    "cups": 3,
    "createdAt": "2026-12-18T15:30:00Z"
  }
}
```

### 2. Get Profile & Cup History
`GET /users/{userId}`

**Response (`200 OK`):**
```json
{
  "user": {
    "userId": "+919876543210",
    "name": "Lakshmi Paati",
    "flat": "A-102",
    "phone": "+919876543210",
    "cups": 3,
    "createdAt": "2026-12-18T15:30:00Z"
  },
  "cupHistory": [
    {
      "logId": "log_...",
      "userId": "+919876543210",
      "postId": "welcome",
      "change": 3,
      "reason": "Welcome bonus",
      "time": "2026-12-18T15:30:00Z"
    }
  ]
}
```

---

## Posts

### 3. Create Request or Offer
`POST /posts`

**Cup rules:**
- Normal `request` (`urgent: false`): costs **1 cup** if user has >= 1 cup. If user has `0` cups, they can still post (cups stays `0`, lower priority).
- Urgent `request` (`urgent: true`): **0 cups** (free).
- `offer`: **0 cups** (free). Defaults `cookedAt` to now and `expiresAt` to +4 hours if omitted.

**Request (`request`):**
```json
{
  "userId": "+919876543210",
  "type": "request",
  "item": "Eggs",
  "quantity": "2",
  "urgent": false,
  "notes": "Need for dinner"
}
```

**Request (`offer`):**
```json
{
  "userId": "+919811122233",
  "type": "offer",
  "item": "Sweet Pongal",
  "quantity": "6 portions",
  "urgent": false,
  "cookedAt": "2026-12-18T14:00:00Z",
  "expiresAt": "2026-12-18T18:00:00Z"
}
```

**Response (`201 Created`):**
```json
{
  "post": {
    "postId": "post_8f2a1c9d",
    "type": "request",
    "item": "Eggs",
    "quantity": "2",
    "urgent": false,
    "notes": "Need for dinner",
    "status": "open",
    "createdBy": "+919876543210",
    "createdByName": "Lakshmi Paati",
    "createdByFlat": "A-102",
    "creatorCups": 2,
    "claimedBy": null,
    "claimedByName": null,
    "claimedByFlat": null,
    "cookedAt": null,
    "expiresAt": null,
    "safetyNote": null,
    "createdAt": "2026-12-18T15:35:00Z",
    "claimedAt": null,
    "completedAt": null,
    "priorityReason": "2 cups"
  },
  "userCups": 2
}
```

---

### 4. List Posts (Sorted by Priority)
`GET /posts?type=request&status=open`

Query params (all optional):
- `type`: `request` | `offer`
- `status`: `open` (default) | `claimed` | `completed` | `expired` | `all`
- `userId`: filter posts created by or claimed by this user

**Sorting (for `open` posts):**
1. `urgent = true` first
2. Creator's current `cups` descending
3. Earliest `createdAt` ascending

**Response (`200 OK`):**
```json
{
  "posts": [
    {
      "postId": "post_...",
      "type": "request",
      "item": "Baby milk powder",
      "quantity": "1 tin",
      "urgent": true,
      "status": "open",
      "createdBy": "+919800000001",
      "createdByName": "Priya",
      "createdByFlat": "B-301",
      "creatorCups": 1,
      "priorityReason": "Urgent",
      "createdAt": "2026-12-18T15:32:00Z"
    }
  ]
}
```

---

### 5. Claim a Post (One-Claim Lock)
`POST /posts/{postId}/claim`

Uses DynamoDB conditional update (`status = :open`). Second neighbour gets `409 Conflict`.

**Request:**
```json
{
  "userId": "+919822233344"
}
```

**Success (`200 OK`):**
```json
{
  "post": {
    "postId": "post_8f2a1c9d",
    "status": "claimed",
    "claimedBy": "+919822233344",
    "claimedByName": "Karthik",
    "claimedByFlat": "C-404",
    "claimedAt": "2026-12-18T15:36:00Z"
  }
}
```

**Blocked Second Tap (`409 Conflict`):**
```json
{
  "error": "already claimed",
  "message": "This post has already been claimed by another neighbour."
}
```

---

### 6. Confirm Handover ("Received")
`POST /posts/{postId}/confirm`

Receiver taps **Received**. Post becomes `completed` and the **helper** earns **+1 cup**:
- For a `request`: `createdBy` (receiver) confirms -> `claimedBy` (helper) gets `+1` cup.
- For an `offer`: `claimedBy` (receiver) confirms -> `createdBy` (helper) gets `+1` cup.

**Request:**
```json
{
  "userId": "+919876543210"
}
```

**Response (`200 OK`):**
```json
{
  "post": {
    "postId": "post_8f2a1c9d",
    "status": "completed",
    "completedAt": "2026-12-18T15:45:00Z"
  },
  "helperId": "+919822233344",
  "helperCups": 4
}
```

**Error Codes:**
- `400 Bad Request`: missing/invalid fields
- `403 Forbidden`: wrong user trying to confirm, or trying to claim own post
- `404 Not Found`: unknown `postId` or `userId`
- `409 Conflict`: post already claimed / not in `claimed` state / expired
