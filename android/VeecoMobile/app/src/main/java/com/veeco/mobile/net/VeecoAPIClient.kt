package com.veeco.mobile.net

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.Base64
import com.veeco.mobile.model.*
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.BufferedReader
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.FileOutputStream
import java.io.InputStreamReader
import java.net.URLEncoder
import java.util.UUID
import java.util.concurrent.TimeUnit
import kotlin.math.max
import kotlin.math.roundToInt

sealed class VeecoAPIException(message: String) : Exception(message) {
    class NotConnected : VeecoAPIException("尚未连接到 Mac 工作台")
    class Unauthorized : VeecoAPIException("设备会话已失效，请重新输入配对码或扫码绑定")
    class InvalidURL : VeecoAPIException("无效的终端地址")
    class ServerError(val status: Int, msg: String) : VeecoAPIException(msg.ifBlank { "请求失败（HTTP $status）" })
}

data class StateFetchResult(
    val notModified: Boolean,
    val etag: String?,
    val state: WorkbenchState?
)

data class TaskSSEEvent(
    val event: String,
    val data: Map<String, String>
)

data class AgentChatResponse(
    val threadID: String?,
    val thread: AgentThreadDetail?,
    val state: WorkbenchState?
)

class VeecoAPIClient(
    private val baseURLProvider: () -> String?,
    private val pinProvider: () -> String,
    private val tokenProvider: () -> String?,
    private val onTokenCaptured: (String) -> Unit,
    private val onUnauthorized: () -> Unit
) {
    private val jsonMediaType = "application/json; charset=utf-8".toMediaType()

    companion object {
        const val MAX_VIDEO_BYTES = 120L * 1024L * 1024L
        const val MAX_FILE_BYTES = 64L * 1024L * 1024L
        const val MAX_IMAGE_BYTES = 24 * 1024 * 1024
    }

    private val apiClient: OkHttpClient = CertificatePinning.configurePinning(
        OkHttpClient.Builder()
            .connectTimeout(12, TimeUnit.SECONDS)
            .readTimeout(45, TimeUnit.SECONDS)
            .writeTimeout(45, TimeUnit.SECONDS)
            .retryOnConnectionFailure(true),
        pinProvider
    ).build()

    private val streamClient: OkHttpClient = CertificatePinning.configurePinning(
        OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(5, TimeUnit.MINUTES)
            .writeTimeout(30, TimeUnit.SECONDS),
        pinProvider
    ).build()

    private fun buildRequest(
        path: String,
        method: String = "GET",
        jsonBody: String? = null,
        extraHeaders: Map<String, String> = emptyMap()
    ): Request {
        val base = baseURLProvider()?.trim()?.trimEnd('/') ?: throw VeecoAPIException.NotConnected()
        if (base.isEmpty()) throw VeecoAPIException.NotConnected()
        val normalizedPath = if (path.startsWith("/")) path else "/$path"
        val url = base + normalizedPath
        val builder = Request.Builder()
            .url(url)
            .header("User-Agent", "Veeco-Android/1.0 (Android; Native Jetpack Compose)")
            .header("Accept", extraHeaders["Accept"] ?: "application/json")
            .header("Cache-Control", "no-cache")

        val token = tokenProvider()
        if (!token.isNullOrBlank()) {
            builder.header("Cookie", "apliot=$token")
        }
        for ((k, v) in extraHeaders) {
            builder.header(k, v)
        }
        when (method.uppercase()) {
            "POST" -> builder.post((jsonBody ?: "{}").toRequestBody(jsonMediaType))
            "PUT" -> builder.put((jsonBody ?: "{}").toRequestBody(jsonMediaType))
            "DELETE" -> builder.delete(jsonBody?.toRequestBody(jsonMediaType))
            else -> builder.get()
        }
        return builder.build()
    }

    private fun extractSessionCookie(headers: okhttp3.Headers): String? {
        for (raw in headers.values("Set-Cookie")) {
            for (seg in raw.split(";")) {
                val t = seg.trim()
                if (t.startsWith("apliot=")) {
                    val v = t.removePrefix("apliot=")
                    if (v.isNotEmpty()) return v
                }
            }
        }
        return null
    }

    private suspend fun performRaw(
        path: String,
        method: String = "GET",
        jsonBody: String? = null,
        extraHeaders: Map<String, String> = emptyMap(),
        readTimeoutSeconds: Long? = null
    ): Pair<ByteArray, okhttp3.Response> = withContext(Dispatchers.IO) {
        val req = buildRequest(path, method, jsonBody, extraHeaders)
        val client = if (readTimeoutSeconds != null) {
            apiClient.newBuilder().readTimeout(readTimeoutSeconds, TimeUnit.SECONDS).build()
        } else apiClient
        val resp = client.newCall(req).execute()
        val bodyBytes = resp.body?.bytes() ?: ByteArray(0)
        extractSessionCookie(resp.headers)?.let { onTokenCaptured(it) }
        if (resp.code == 401) {
            resp.close()
            onUnauthorized()
            throw VeecoAPIException.Unauthorized()
        }
        if (resp.code !in 200..399) {
            val msg = runCatching {
                VeecoJson.parseToJsonElement(bodyBytes.decodeToString())
                    .jsonObject["error"]?.jsonPrimitive?.contentOrNull.orEmpty()
            }.getOrDefault("")
            val code = resp.code
            resp.close()
            throw VeecoAPIException.ServerError(code, msg)
        }
        bodyBytes to resp
    }

    // MARK: - Auth & State

    // Bind the request to this probe's winner. Never send an existing session cookie with a pair code.
    suspend fun pair(code: String, baseOverride: String? = null) = withContext(Dispatchers.IO) {
        val base = (baseOverride ?: baseURLProvider())?.trim()?.trimEnd('/') ?: throw VeecoAPIException.NotConnected()
        if (base.isEmpty()) throw VeecoAPIException.NotConnected()
        if (RelayEndpoint.isInvalid(base)) throw VeecoAPIException.InvalidURL()
        val body = JsonObject(mapOf("code" to JsonPrimitive(code))).toString()
        val req = Request.Builder()
            .url("$base/api/pair")
            .header("User-Agent", "Veeco-Android/1.0 (Android; Native Jetpack Compose)")
            .header("Accept", "application/json")
            .header("Cache-Control", "no-cache")
            .post(body.toRequestBody(jsonMediaType))
            .build()
        val client = apiClient.newBuilder().readTimeout(12, TimeUnit.SECONDS).build()
        client.newCall(req).execute().use { resp ->
            val bodyBytes = resp.body?.bytes() ?: ByteArray(0)
            val token = extractSessionCookie(resp.headers)
            if (resp.code == 200 && !token.isNullOrBlank()) {
                onTokenCaptured(token)
                return@withContext
            }
            if (resp.code == 404 && RelayEndpoint.isRelay(base)) {
                throw VeecoAPIException.ServerError(404, "未找到云中继配对接口，请检查节点地址或重新导入 Mac 绑定链接。")
            }
            val msg = runCatching {
                VeecoJson.parseToJsonElement(bodyBytes.decodeToString())
                    .jsonObject["error"]?.jsonPrimitive?.contentOrNull.orEmpty()
            }.getOrDefault("")
            throw VeecoAPIException.ServerError(resp.code, msg)
        }
    }

    suspend fun fetchState(etag: String? = null): StateFetchResult {
        val headers = if (!etag.isNullOrBlank()) mapOf("If-None-Match" to etag) else emptyMap()
        val (bytes, resp) = performRaw("/api/state?scope=mobile&lite=1", "GET", extraHeaders = headers, readTimeoutSeconds = 20)
        val newEtag = resp.header("ETag")
        val code = resp.code
        resp.close()
        if (code == 304) {
            return StateFetchResult(notModified = true, etag = newEtag ?: etag, state = null)
        }
        val state = VeecoJson.decodeFromString(WorkbenchState.serializer(), bytes.decodeToString())
        return StateFetchResult(notModified = false, etag = newEtag, state = state)
    }

    // MARK: - Tasks & Candidates

    suspend fun fetchCandidateDetail(id: String): CandidateItem {
        val (bytes, resp) = performRaw("/api/candidate/$id")
        resp.close()
        return VeecoJson.decodeFromString(CandidateItem.serializer(), bytes.decodeToString())
    }

    suspend fun fetchTaskDetail(id: String): TaskDetail {
        val (bytes, resp) = performRaw("/api/task/$id")
        resp.close()
        return VeecoJson.decodeFromString(TaskDetail.serializer(), bytes.decodeToString())
    }

    suspend fun confirmCandidate(id: String, version: Int) {
        val body = JsonObject(
            mapOf(
                "items" to JsonArray(
                    listOf(JsonObject(mapOf("id" to JsonPrimitive(id), "version" to JsonPrimitive(version))))
                )
            )
        ).toString()
        performRaw("/api/confirm", "POST", body).second.close()
    }

    suspend fun ignoreCandidate(id: String, version: Int) {
        val body = JsonObject(mapOf("id" to JsonPrimitive(id), "version" to JsonPrimitive(version))).toString()
        performRaw("/api/candidate/ignore", "POST", body).second.close()
    }

    suspend fun submitTask(
        line: String,
        title: String,
        bodyText: String,
        agent: String,
        execMode: String,
        planMode: Boolean,
        priority: Int,
        runImmediately: Boolean,
        attachmentIDs: List<String>,
        modelParams: ModelParams? = null,
        requestID: String = UUID.randomUUID().toString()
    ): String? {
        val isLocal = agent == "local"
        val flow = if (isLocal) "archive" else if (planMode) "brief" else "auto"
        val actualAgent = if (isLocal) "auto" else agent
        val criteria = if (flow == "archive") "内容与原始输入完全一致" else ""
        val map = mutableMapOf<String, kotlinx.serialization.json.JsonElement>(
            "line" to JsonPrimitive(line),
            "title" to JsonPrimitive(title),
            "body" to JsonPrimitive(bodyText),
            "flow" to JsonPrimitive(flow),
            "criteria" to JsonPrimitive(criteria),
            "agent" to JsonPrimitive(actualAgent),
            "reviewer" to JsonPrimitive(actualAgent),
            "exec_mode" to JsonPrimitive(execMode),
            "plan_mode" to JsonPrimitive(planMode && !isLocal),
            "priority" to JsonPrimitive(priority),
            "attachments" to JsonArray(attachmentIDs.map { JsonPrimitive(it) }),
            "target" to JsonPrimitive(""),
            "request_id" to JsonPrimitive(requestID)
        )
        if (!isLocal) {
            modelParams?.toJsonObjectOrNull()?.let { map["model_params"] = it }
        }
        val payload = JsonObject(map).toString()
        val endpoint = if (runImmediately) "/api/candidate/run" else "/api/candidate"
        val (bytes, resp) = performRaw(endpoint, "POST", payload)
        resp.close()
        return runCatching {
            VeecoJson.parseToJsonElement(bytes.decodeToString()).jsonObject["id"]?.jsonPrimitive?.contentOrNull
        }.getOrNull()
    }

    suspend fun ackTask(id: String, acked: Boolean = true) {
        val body = JsonObject(buildMap {
            put("id", JsonPrimitive(id))
            put("acked", JsonPrimitive(acked))
            if (acked) {
                put("verify", JsonPrimitive(true))
                put("verify_source", JsonPrimitive("manual"))
            }
        }).toString()
        performRaw("/api/task/ack", "POST", body).second.close()
    }

    suspend fun taskAction(id: String, action: String, revision: Int) {
        val body = JsonObject(
            mapOf("id" to JsonPrimitive(id), "action" to JsonPrimitive(action), "revision" to JsonPrimitive(revision))
        ).toString()
        performRaw("/api/task/action", "POST", body).second.close()
    }

    suspend fun followupTask(
        id: String,
        prompt: String,
        revision: Int,
        agent: String? = null,
        execMode: String? = null,
        planMode: Boolean = false,
        attachmentIDs: List<String> = emptyList(),
        modelParams: ModelParams? = null
    ) {
        val map = mutableMapOf<String, kotlinx.serialization.json.JsonElement>(
            "id" to JsonPrimitive(id),
            "prompt" to JsonPrimitive(prompt),
            "revision" to JsonPrimitive(revision),
            "plan_mode" to JsonPrimitive(planMode)
        )
        if (!agent.isNullOrBlank()) map["agent"] = JsonPrimitive(agent)
        if (!execMode.isNullOrBlank()) map["exec_mode"] = JsonPrimitive(execMode)
        if (attachmentIDs.isNotEmpty()) map["attachment_ids"] = JsonArray(attachmentIDs.map { JsonPrimitive(it) })
        modelParams?.toJsonObjectOrNull()?.let { map["model_params"] = it }
        performRaw("/api/task/followup", "POST", JsonObject(map).toString()).second.close()
    }

    suspend fun supplementTask(
        id: String,
        revision: Int,
        bodyText: String,
        attachmentIDs: List<String> = emptyList(),
        interrupt: Boolean = true
    ): Boolean {
        val map = mutableMapOf<String, kotlinx.serialization.json.JsonElement>(
            "id" to JsonPrimitive(id),
            "revision" to JsonPrimitive(revision),
            "action" to JsonPrimitive("material"),
            "body" to JsonPrimitive(bodyText),
            "interrupt" to JsonPrimitive(interrupt)
        )
        if (attachmentIDs.isNotEmpty()) map["attachment_ids"] = JsonArray(attachmentIDs.map { JsonPrimitive(it) })
        val (bytes, resp) = performRaw("/api/task/action", "POST", JsonObject(map).toString())
        resp.close()
        return runCatching {
            VeecoJson.parseToJsonElement(bytes.decodeToString()).jsonObject["interrupted"]?.jsonPrimitive?.booleanOrNull
        }.getOrNull() ?: false
    }

    suspend fun stopTask(id: String, revision: Int) {
        taskAction(id, "stop", revision)
    }

    suspend fun enqueueMessage(taskId: String, text: String) {
        val body = JsonObject(mapOf("id" to JsonPrimitive(taskId), "text" to JsonPrimitive(text))).toString()
        performRaw("/api/task/queue/add", "POST", body).second.close()
    }

    suspend fun answerQuestion(taskId: String, answer: String, optionIndex: Int?, revision: Int) {
        val map = mutableMapOf<String, kotlinx.serialization.json.JsonElement>(
            "id" to JsonPrimitive(taskId),
            "answer" to JsonPrimitive(answer),
            "revision" to JsonPrimitive(revision)
        )
        if (optionIndex != null) map["option_index"] = JsonPrimitive(optionIndex)
        performRaw("/api/task/question/answer", "POST", JsonObject(map).toString()).second.close()
    }

    suspend fun confirmPlan(taskId: String, decision: String, revision: Int, feedback: String = "") {
        val map = mutableMapOf<String, kotlinx.serialization.json.JsonElement>(
            "id" to JsonPrimitive(taskId),
            "decision" to JsonPrimitive(decision),
            "revision" to JsonPrimitive(revision),
            "request_id" to JsonPrimitive(UUID.randomUUID().toString())
        )
        if (feedback.isNotBlank()) map["feedback"] = JsonPrimitive(feedback)
        performRaw("/api/task/plan/confirm", "POST", JsonObject(map).toString()).second.close()
    }

    suspend fun togglePin(kind: String, id: String, pinned: Boolean) {
        val body = JsonObject(
            mapOf(
                "kind" to JsonPrimitive(kind),
                "id" to JsonPrimitive(id),
                "pinned" to JsonPrimitive(pinned),
                "light" to JsonPrimitive(true)
            )
        ).toString()
        performRaw("/api/pin", "POST", body).second.close()
    }

    suspend fun toggleArchive(kind: String, id: String, archived: Boolean) {
        val body = JsonObject(
            mapOf("kind" to JsonPrimitive(kind), "id" to JsonPrimitive(id), "archived" to JsonPrimitive(archived))
        ).toString()
        performRaw("/api/archive", "POST", body).second.close()
    }

    suspend fun deleteItem(kind: String, id: String) {
        val body = JsonObject(
            mapOf(
                "kind" to JsonPrimitive(kind),
                "id" to JsonPrimitive(id),
                "light" to JsonPrimitive(true)
            )
        ).toString()
        performRaw("/api/item/delete", "POST", body).second.close()
    }

    suspend fun uploadVideo(line: String, filename: String, mime: String, file: File): UploadedAttachment =
        withContext(Dispatchers.IO) {
            val cleanName = filename.ifBlank { "video.mp4" }
            val fileSize = file.length()
            if (fileSize <= 0L) throw VeecoAPIException.ServerError(400, "视频文件为空")
            if (fileSize > MAX_VIDEO_BYTES) throw VeecoAPIException.ServerError(413, "视频文件超过 120MB 上限")
            val base = baseURLProvider()?.trim()?.trimEnd('/') ?: throw VeecoAPIException.NotConnected()
            if (base.isEmpty()) throw VeecoAPIException.NotConnected()
            val cleanMime = mime.ifBlank { "video/mp4" }
            val encodedName = URLEncoder.encode(cleanName, "UTF-8").replace("+", "%20")
            val builder = Request.Builder()
                .url("$base/api/office/upload")
                .header("User-Agent", "Veeco-Android/1.0 (Android; Native Jetpack Compose)")
                .header("Accept", "application/json")
                .header("Cache-Control", "no-cache")
                .header("X-Veeco-Line", line)
                .header("X-Veeco-Filename", encodedName)
                .header("X-Veeco-Kind", "video")
            val token = tokenProvider()
            if (!token.isNullOrBlank()) builder.header("Cookie", "apliot=$token")
            builder.post(file.asRequestBody(cleanMime.toMediaTypeOrNull()))
            val client = apiClient.newBuilder()
                .readTimeout(300, TimeUnit.SECONDS)
                .writeTimeout(300, TimeUnit.SECONDS)
                .build()
            val resp = client.newCall(builder.build()).execute()
            val bodyBytes = resp.body?.bytes() ?: ByteArray(0)
            extractSessionCookie(resp.headers)?.let { onTokenCaptured(it) }
            if (resp.code == 401) {
                resp.close()
                onUnauthorized()
                throw VeecoAPIException.Unauthorized()
            }
            if (resp.code !in 200..399) {
                val msg = runCatching {
                    VeecoJson.parseToJsonElement(bodyBytes.decodeToString())
                        .jsonObject["error"]?.jsonPrimitive?.contentOrNull.orEmpty()
                }.getOrDefault("")
                val code = resp.code
                resp.close()
                throw VeecoAPIException.ServerError(code, msg)
            }
            resp.close()
            val str = bodyBytes.decodeToString()
            runCatching { VeecoJson.decodeFromString(UploadedAttachment.serializer(), str) }
                .getOrNull()?.takeIf { it.id.isNotBlank() }
                ?: run {
                    val obj = VeecoJson.parseToJsonElement(str).jsonObject
                    val aid = obj["id"]?.jsonPrimitive?.contentOrNull
                        ?: throw VeecoAPIException.ServerError(500, "视频上传未返回附件 ID")
                    UploadedAttachment(
                        id = aid,
                        filename = obj["filename"]?.jsonPrimitive?.contentOrNull ?: cleanName,
                        mime = obj["mime"]?.jsonPrimitive?.contentOrNull ?: cleanMime,
                        kind = obj["kind"]?.jsonPrimitive?.contentOrNull ?: "video",
                        size = fileSize,
                        url = obj["url"]?.jsonPrimitive?.contentOrNull ?: "/api/office/upload/$aid",
                        posterUrl = obj["poster_url"]?.jsonPrimitive?.contentOrNull.orEmpty()
                    )
                }
        }

    suspend fun uploadFile(line: String, filename: String, mime: String, file: File): UploadedAttachment =
        withContext(Dispatchers.IO) {
            val cleanName = filename.ifBlank { "attachment.bin" }
            val fileSize = file.length()
            if (fileSize <= 0L) throw VeecoAPIException.ServerError(400, "文件为空")
            if (fileSize > MAX_FILE_BYTES) throw VeecoAPIException.ServerError(413, "文件超过 64MB 上限")
            val base = baseURLProvider()?.trim()?.trimEnd('/') ?: throw VeecoAPIException.NotConnected()
            if (base.isEmpty()) throw VeecoAPIException.NotConnected()
            val cleanMime = mime.ifBlank { "application/octet-stream" }
            val encodedName = URLEncoder.encode(cleanName, "UTF-8").replace("+", "%20")
            val builder = Request.Builder()
                .url("$base/api/office/upload")
                .header("User-Agent", "Veeco-Android/1.0 (Android; Native Jetpack Compose)")
                .header("Accept", "application/json")
                .header("Cache-Control", "no-cache")
                .header("X-Veeco-Line", line)
                .header("X-Veeco-Filename", encodedName)
                .header("X-Veeco-Kind", "file")
            val token = tokenProvider()
            if (!token.isNullOrBlank()) builder.header("Cookie", "apliot=$token")
            builder.post(file.asRequestBody(cleanMime.toMediaTypeOrNull()))
            val client = apiClient.newBuilder()
                .readTimeout(180, TimeUnit.SECONDS)
                .writeTimeout(180, TimeUnit.SECONDS)
                .build()
            val resp = client.newCall(builder.build()).execute()
            val bodyBytes = resp.body?.bytes() ?: ByteArray(0)
            extractSessionCookie(resp.headers)?.let { onTokenCaptured(it) }
            if (resp.code == 401) {
                resp.close()
                onUnauthorized()
                throw VeecoAPIException.Unauthorized()
            }
            if (resp.code !in 200..399) {
                val msg = runCatching {
                    VeecoJson.parseToJsonElement(bodyBytes.decodeToString())
                        .jsonObject["error"]?.jsonPrimitive?.contentOrNull.orEmpty()
                }.getOrDefault("")
                val code = resp.code
                resp.close()
                throw VeecoAPIException.ServerError(code, msg)
            }
            resp.close()
            val str = bodyBytes.decodeToString()
            runCatching { VeecoJson.decodeFromString(UploadedAttachment.serializer(), str) }
                .getOrNull()?.takeIf { it.id.isNotBlank() }
                ?: run {
                    val obj = VeecoJson.parseToJsonElement(str).jsonObject
                    val aid = obj["id"]?.jsonPrimitive?.contentOrNull
                        ?: throw VeecoAPIException.ServerError(500, "文件上传未返回附件 ID")
                    UploadedAttachment(
                        id = aid,
                        filename = obj["filename"]?.jsonPrimitive?.contentOrNull ?: cleanName,
                        mime = obj["mime"]?.jsonPrimitive?.contentOrNull ?: cleanMime,
                        kind = obj["kind"]?.jsonPrimitive?.contentOrNull ?: "file",
                        size = fileSize,
                        url = obj["url"]?.jsonPrimitive?.contentOrNull ?: "/api/office/upload/$aid"
                    )
                }
        }

    suspend fun downloadAuthenticatedFile(path: String, destFile: File): File = withContext(Dispatchers.IO) {
        destFile.parentFile?.mkdirs()
        val tmpFile = File(destFile.parentFile, "${destFile.name}.tmp")
        val req = buildRequest(path, extraHeaders = mapOf("Accept" to "*/*"))
        val client = apiClient.newBuilder().readTimeout(180, TimeUnit.SECONDS).build()
        val resp = client.newCall(req).execute()
        try {
            extractSessionCookie(resp.headers)?.let { onTokenCaptured(it) }
            if (resp.code == 401) {
                onUnauthorized()
                throw VeecoAPIException.Unauthorized()
            }
            if (resp.code !in 200..399) {
                val errText = runCatching { resp.body?.string().orEmpty() }.getOrDefault("")
                val msg = runCatching {
                    VeecoJson.parseToJsonElement(errText).jsonObject["error"]?.jsonPrimitive?.contentOrNull.orEmpty()
                }.getOrDefault("")
                throw VeecoAPIException.ServerError(resp.code, msg)
            }
            val bodyStream = resp.body?.byteStream() ?: throw VeecoAPIException.ServerError(500, "空响应体")
            FileOutputStream(tmpFile).use { out ->
                bodyStream.use { input ->
                    val buf = ByteArray(64 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n <= 0) break
                        out.write(buf, 0, n)
                    }
                }
            }
            if (destFile.exists()) destFile.delete()
            if (!tmpFile.renameTo(destFile)) {
                tmpFile.copyTo(destFile, overwrite = true)
                tmpFile.delete()
            }
            destFile
        } finally {
            resp.close()
            if (tmpFile.exists()) tmpFile.delete()
        }
    }

    suspend fun uploadImage(line: String, filename: String, rawBytes: ByteArray): UploadedAttachment =
        withContext(Dispatchers.IO) {
            val (preparedBytes, mime, cleanName) = prepareImageForUpload(rawBytes, filename)
            val base = baseURLProvider()?.trim()?.trimEnd('/') ?: throw VeecoAPIException.NotConnected()
            if (base.isEmpty()) throw VeecoAPIException.NotConnected()
            val encodedName = URLEncoder.encode(cleanName, "UTF-8").replace("+", "%20")
            val reqBuilder = Request.Builder()
                .url("$base/api/office/upload")
                .header("User-Agent", "Veeco-Android/1.0 (Android; Native Jetpack Compose)")
                .header("Accept", "application/json")
                .header("Cache-Control", "no-cache")
                .header("X-Veeco-Line", line)
                .header("X-Veeco-Filename", encodedName)
            val token = tokenProvider()
            if (!token.isNullOrBlank()) reqBuilder.header("Cookie", "apliot=$token")
            reqBuilder.post(preparedBytes.toRequestBody(mime.toMediaTypeOrNull()))
            val client = apiClient.newBuilder()
                .readTimeout(120, TimeUnit.SECONDS)
                .writeTimeout(120, TimeUnit.SECONDS)
                .build()
            val resp = client.newCall(reqBuilder.build()).execute()
            val str: String
            try {
                val bodyBytes = resp.body?.bytes() ?: ByteArray(0)
                extractSessionCookie(resp.headers)?.let { onTokenCaptured(it) }
                if (resp.code == 401) {
                    onUnauthorized()
                    throw VeecoAPIException.Unauthorized()
                }
                if (resp.code == 415 || resp.code == 400) {
                    // Backward-compatible fallback for older servers expecting JSON base64
                    val b64 = "data:$mime;base64," + Base64.encodeToString(preparedBytes, Base64.NO_WRAP)
                    val payload = JsonObject(
                        mapOf(
                            "line" to JsonPrimitive(line),
                            "filename" to JsonPrimitive(cleanName),
                            "data_base64" to JsonPrimitive(b64)
                        )
                    ).toString()
                    val (legacyBytes, legacyResp) = performRaw("/api/office/upload", "POST", payload, readTimeoutSeconds = 120)
                    legacyResp.close()
                    str = legacyBytes.decodeToString()
                } else if (resp.code !in 200..399) {
                    val msg = runCatching {
                        VeecoJson.parseToJsonElement(bodyBytes.decodeToString())
                            .jsonObject["error"]?.jsonPrimitive?.contentOrNull.orEmpty()
                    }.getOrDefault("")
                    throw VeecoAPIException.ServerError(resp.code, msg)
                } else {
                    str = bodyBytes.decodeToString()
                }
            } finally {
                resp.close()
            }
            runCatching { VeecoJson.decodeFromString(UploadedAttachment.serializer(), str) }
                .getOrNull()?.takeIf { it.id.isNotBlank() }
                ?: run {
                    val obj = VeecoJson.parseToJsonElement(str).jsonObject
                    val aid = obj["id"]?.jsonPrimitive?.contentOrNull
                        ?: throw VeecoAPIException.ServerError(500, "上传未返回附件 ID")
                    UploadedAttachment(
                        id = aid,
                        filename = obj["filename"]?.jsonPrimitive?.contentOrNull ?: cleanName,
                        mime = obj["mime"]?.jsonPrimitive?.contentOrNull ?: mime,
                        kind = "image",
                        size = preparedBytes.size.toLong(),
                        url = obj["url"]?.jsonPrimitive?.contentOrNull ?: "/api/office/upload/$aid"
                    )
                }
        }

    private fun prepareImageForUpload(raw: ByteArray, originalName: String): Triple<ByteArray, String, String> {
        val maxBytes = MAX_IMAGE_BYTES
        val fastPassBytes = 1_500_000
        val targetMaxDim = 1600
        val detected = detectImageFormat(raw)
        if (detected?.first == "image/gif" && raw.size <= maxBytes) {
            val name = originalName.ifBlank { "photo.gif" }
            return Triple(raw, "image/gif", name)
        }
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(raw, 0, raw.size, bounds)
        val longest = max(bounds.outWidth, bounds.outHeight)
        if (detected != null && raw.size <= fastPassBytes && longest in 1..targetMaxDim) {
            val name = originalName.ifBlank { "photo${detected.second}" }
            return Triple(raw, detected.first, name)
        }
        val decodeOpts = BitmapFactory.Options()
        if (longest > targetMaxDim * 2) {
            var sample = 1
            while (longest / (sample * 2) >= targetMaxDim) sample *= 2
            decodeOpts.inSampleSize = sample
        }
        val bmp = BitmapFactory.decodeByteArray(raw, 0, raw.size, decodeOpts)
        if (bmp != null) {
            val scaled = downscaleBitmap(bmp, targetMaxDim)
            val stem = originalName.substringBeforeLast('.', "photo").ifBlank { "photo" }
            for (q in listOf(84, 74, 62)) {
                val out = ByteArrayOutputStream()
                scaled.compress(Bitmap.CompressFormat.JPEG, q, out)
                val arr = out.toByteArray()
                if (arr.size <= 3_500_000 || (q <= 62 && arr.size <= maxBytes)) {
                    if (detected?.first == "image/jpeg" && raw.size < arr.size && raw.size <= maxBytes && longest in 1..targetMaxDim) {
                        val name = originalName.ifBlank { "photo.jpg" }
                        return Triple(raw, "image/jpeg", name)
                    }
                    return Triple(arr, "image/jpeg", "$stem.jpg")
                }
            }
            val smaller = downscaleBitmap(bmp, 1280)
            val out = ByteArrayOutputStream()
            smaller.compress(Bitmap.CompressFormat.JPEG, 65, out)
            return Triple(out.toByteArray(), "image/jpeg", "$stem.jpg")
        }
        return Triple(raw, detected?.first ?: "image/jpeg", originalName.ifBlank { "photo.jpg" })
    }

    private fun detectImageFormat(b: ByteArray): Pair<String, String>? {
        if (b.size < 12) return null
        val u0 = b[0].toInt() and 0xFF
        val u1 = b[1].toInt() and 0xFF
        val u2 = b[2].toInt() and 0xFF
        val u3 = b[3].toInt() and 0xFF
        if (u0 == 0x89 && u1 == 0x50 && u2 == 0x4E && u3 == 0x47) return "image/png" to ".png"
        if (u0 == 0xFF && u1 == 0xD8 && u2 == 0xFF) return "image/jpeg" to ".jpg"
        if (u0 == 0x47 && u1 == 0x49 && u2 == 0x46) return "image/gif" to ".gif"
        if (u0 == 0x52 && u1 == 0x49 && u2 == 0x46 && u3 == 0x46 &&
            (b[8].toInt() and 0xFF) == 0x57 && (b[9].toInt() and 0xFF) == 0x45 &&
            (b[10].toInt() and 0xFF) == 0x42 && (b[11].toInt() and 0xFF) == 0x50
        ) return "image/webp" to ".webp"
        return null
    }

    private fun downscaleBitmap(bmp: Bitmap, maxDim: Int): Bitmap {
        val longest = max(bmp.width, bmp.height)
        if (longest <= maxDim || longest <= 0) return bmp
        val scale = maxDim.toFloat() / longest.toFloat()
        return Bitmap.createScaledBitmap(
            bmp,
            (bmp.width * scale).roundToInt().coerceAtLeast(1),
            (bmp.height * scale).roundToInt().coerceAtLeast(1),
            true
        )
    }

    suspend fun fetchAuthenticatedData(path: String): ByteArray {
        val (bytes, resp) = performRaw(path, readTimeoutSeconds = 45)
        resp.close()
        return bytes
    }

    // MARK: - Workflows

    suspend fun decideWorkflowGate(runId: String, revision: Int, decision: String, comment: String = "") {
        val body = JsonObject(
            mapOf(
                "run_id" to JsonPrimitive(runId),
                "revision" to JsonPrimitive(revision),
                "decision" to JsonPrimitive(decision),
                "comment" to JsonPrimitive(comment)
            )
        ).toString()
        performRaw("/api/my-workflows/run/decide", "POST", body).second.close()
    }

    suspend fun runWorkflow(workflowId: String, input: String) {
        val body = JsonObject(
            mapOf("id" to JsonPrimitive(workflowId), "trigger_input" to JsonPrimitive(input))
        ).toString()
        performRaw("/api/my-workflows/run", "POST", body).second.close()
    }

    // MARK: - Agent Chat & Bot Group

    private fun parseBotThreadPayload(rawJson: String): AgentThreadDetail? {
        val elem = runCatching { VeecoJson.parseToJsonElement(rawJson) }.getOrNull() ?: return null
        val obj = elem as? JsonObject ?: return null
        val threadElem = obj["thread"]
        if (threadElem is JsonObject) {
            return runCatching { VeecoJson.decodeFromJsonElement(AgentThreadDetail.serializer(), threadElem) }.getOrNull()
        }
        val topThreadId = (obj["thread_id"] as? JsonPrimitive)?.contentOrNull?.takeIf { it.isNotBlank() && it != "null" }
        if (obj.containsKey("messages")) {
            return runCatching { VeecoJson.decodeFromJsonElement(AgentThreadDetail.serializer(), obj) }.getOrNull()
        }
        if (topThreadId != null && threadElem == null) {
            return AgentThreadDetail(id = topThreadId)
        }
        return null
    }

    suspend fun fetchBotGroup(line: String = ""): List<BotGroupMember> {
        val path = if (line.isNotBlank()) "/api/bot/group?line=${android.net.Uri.encode(line)}" else "/api/bot/group"
        val (bytes, resp) = performRaw(path, readTimeoutSeconds = 20)
        resp.close()
        val elem = runCatching { VeecoJson.parseToJsonElement(bytes.decodeToString()) }.getOrNull()
        return BotGroupMember.parseListFromJson(elem)
    }

    suspend fun fetchBotMemberThread(memberId: String): AgentThreadDetail? {
        val cleanId = memberId.trim().ifBlank { "master" }
        val path = if (cleanId == "master") {
            "/api/bot/thread"
        } else {
            "/api/bot/group/members/${android.net.Uri.encode(cleanId)}/thread"
        }
        val (bytes, resp) = performRaw(path, readTimeoutSeconds = 25)
        resp.close()
        return parseBotThreadPayload(bytes.decodeToString())
    }

    suspend fun startNewBotMemberThread(memberId: String): AgentThreadDetail? {
        val cleanId = memberId.trim().ifBlank { "master" }
        val path = if (cleanId == "master") {
            "/api/bot/thread/new"
        } else {
            "/api/bot/group/members/${android.net.Uri.encode(cleanId)}/thread/new"
        }
        val (bytes, resp) = performRaw(path, "POST", "{}", readTimeoutSeconds = 25)
        resp.close()
        return parseBotThreadPayload(bytes.decodeToString())
    }

    suspend fun createBotGroupMember(
        name: String,
        role: String,
        line: String,
        shape: String = "closeup-fox",
        color: String = "amber"
    ): Pair<BotGroupMember?, List<BotGroupMember>> {
        val payload = JsonObject(
            mapOf(
                "name" to JsonPrimitive(name.trim()),
                "role" to JsonPrimitive(role.trim()),
                "line" to JsonPrimitive(line),
                "shape" to JsonPrimitive(shape.ifBlank { "closeup-fox" }),
                "color" to JsonPrimitive(color.ifBlank { "amber" }),
                "ctx_mode" to JsonPrimitive("rw")
            )
        ).toString()
        val (bytes, resp) = performRaw("/api/bot/group/members", "POST", payload, readTimeoutSeconds = 25)
        resp.close()
        val elem = runCatching { VeecoJson.parseToJsonElement(bytes.decodeToString()) }.getOrNull()
        val obj = elem as? JsonObject
        val createdObj = (obj?.get("member") as? JsonObject)
            ?: (obj?.get("item") as? JsonObject)
            ?: (obj?.get("bot") as? JsonObject)
        val created = createdObj?.let { BotGroupMember.fromJsonObject(it) }
        val members = BotGroupMember.parseListFromJson(elem)
        return created to members
    }

    suspend fun fetchThread(id: String): AgentThreadDetail {
        val (bytes, resp) = performRaw("/api/agent/thread/$id")
        resp.close()
        return VeecoJson.decodeFromString(AgentThreadDetail.serializer(), bytes.decodeToString())
    }

    @Serializable
    private data class WireChatResp(
        @SerialName("thread_id") val threadId: String? = null,
        val thread: AgentThreadDetail? = null,
        val state: WorkbenchState? = null
    )

    @Serializable
    private data class WireStateResp(val state: WorkbenchState? = null)

    @Serializable
    private data class WireArtifactsResp(val items: List<ArtifactItem> = emptyList())

    suspend fun sendAgentChat(
        threadId: String?,
        line: String,
        message: String,
        agent: String,
        createNew: Boolean,
        attachmentIDs: List<String> = emptyList(),
        modelParams: ModelParams? = null,
        pageContext: String? = null,
        botMemberId: String? = null
    ): AgentChatResponse {
        val effectiveContext = pageContext?.takeIf { it.isNotBlank() } ?: "agent"
        val isBotContext = effectiveContext == "bot"
        val map = mutableMapOf<String, kotlinx.serialization.json.JsonElement>(
            "message" to JsonPrimitive(message),
            "line" to JsonPrimitive(line),
            "page_context" to JsonPrimitive(effectiveContext),
            "create_new" to JsonPrimitive(createNew),
            "state_scope" to JsonPrimitive("mobile"),
            "state_lite" to JsonPrimitive(true)
        )
        if (isBotContext) {
            map["remember_selection"] = JsonPrimitive(false)
            map["inherit_project_exec"] = JsonPrimitive(
                (agent.isBlank() || agent == "auto") && modelParams?.isEmpty != false
            )
            if (!botMemberId.isNullOrBlank()) {
                map["bot_member_id"] = JsonPrimitive(botMemberId)
            }
        }
        if (!threadId.isNullOrBlank()) map["thread_id"] = JsonPrimitive(threadId)
        if (agent == "local" || agent == "chat") {
            map["provider_id"] = JsonPrimitive("chat")
        } else if (agent.startsWith("model:")) {
            map["provider_id"] = JsonPrimitive(agent.removePrefix("model:"))
            if (!isBotContext) map["runtime"] = JsonPrimitive("chat")
        } else if (isBotContext && agent.isNotBlank() && agent != "auto") {
            map["cli_agent"] = JsonPrimitive(agent)
            map["exec_agent"] = JsonPrimitive(agent)
        }
        modelParams?.toJsonObjectOrNull()?.let { mp ->
            map["model_params"] = mp
            val pickedModel = modelParams.model.trim()
            if (pickedModel.isNotEmpty()) map["model"] = JsonPrimitive(pickedModel)
        }
        if (attachmentIDs.isNotEmpty()) map["attachment_ids"] = JsonArray(attachmentIDs.map { JsonPrimitive(it) })
        val (bytes, resp) = performRaw("/api/agent/chat", "POST", JsonObject(map).toString(), readTimeoutSeconds = 120)
        resp.close()
        val str = bytes.decodeToString()
        val decoded = runCatching { VeecoJson.decodeFromString(WireChatResp.serializer(), str) }.getOrNull()
        return AgentChatResponse(
            threadID = decoded?.threadId ?: decoded?.thread?.id,
            thread = decoded?.thread,
            state = decoded?.state
        )
    }

    suspend fun confirmProposal(id: String): WorkbenchState? {
        val body = JsonObject(
            mapOf(
                "id" to JsonPrimitive(id),
                "state_scope" to JsonPrimitive("mobile"),
                "state_lite" to JsonPrimitive(true)
            )
        ).toString()
        val (bytes, resp) = performRaw("/api/agent/proposal/confirm", "POST", body)
        resp.close()
        return runCatching { VeecoJson.decodeFromString(WireStateResp.serializer(), bytes.decodeToString()).state }.getOrNull()
    }

    suspend fun dismissProposal(id: String): WorkbenchState? {
        val body = JsonObject(
            mapOf(
                "id" to JsonPrimitive(id),
                "state_scope" to JsonPrimitive("mobile"),
                "state_lite" to JsonPrimitive(true)
            )
        ).toString()
        val (bytes, resp) = performRaw("/api/agent/proposal/dismiss", "POST", body)
        resp.close()
        return runCatching { VeecoJson.decodeFromString(WireStateResp.serializer(), bytes.decodeToString()).state }.getOrNull()
    }

    // MARK: - Artifacts & Devices

    suspend fun fetchArtifacts(line: String = "", query: String = ""): List<ArtifactItem> {
        val params = mutableListOf<String>()
        if (line.isNotBlank()) params += "line=${android.net.Uri.encode(line)}"
        if (query.isNotBlank()) params += "q=${android.net.Uri.encode(query)}"
        val path = if (params.isEmpty()) "/api/artifacts" else "/api/artifacts?${params.joinToString("&")}"
        val (bytes, resp) = performRaw(path)
        resp.close()
        return VeecoJson.decodeFromString(WireArtifactsResp.serializer(), bytes.decodeToString()).items
    }

    suspend fun fetchArtifactPreview(id: String): ArtifactPreview {
        val (bytes, resp) = performRaw("/api/artifact/$id/preview")
        resp.close()
        return VeecoJson.decodeFromString(ArtifactPreview.serializer(), bytes.decodeToString())
    }

    suspend fun createPairCode(): PairCodeResponse {
        val (bytes, resp) = performRaw("/api/device/pair", "POST", "{}")
        resp.close()
        return VeecoJson.decodeFromString(PairCodeResponse.serializer(), bytes.decodeToString())
    }

    suspend fun revokeDevice(id: String) {
        val body = JsonObject(mapOf("id" to JsonPrimitive(id))).toString()
        performRaw("/api/device/revoke", "POST", body).second.close()
    }

    // MARK: - Live SSE Stream

    fun streamTask(id: String): Flow<TaskSSEEvent> = callbackFlow {
        val call = try {
            val req = buildRequest("/api/task/$id/stream", extraHeaders = mapOf("Accept" to "text/event-stream"))
            streamClient.newCall(req)
        } catch (e: Exception) {
            close(e)
            return@callbackFlow
        }

        val worker = Thread {
            try {
                call.execute().use { resp ->
                    if (resp.code !in 200..299) {
                        close()
                        return@Thread
                    }
                    val stream = resp.body?.byteStream() ?: run { close(); return@Thread }
                    val reader = BufferedReader(InputStreamReader(stream, Charsets.UTF_8))
                    var currentEvent = "status"
                    while (!Thread.currentThread().isInterrupted) {
                        val line = reader.readLine() ?: break
                        if (line.startsWith("event:")) {
                            currentEvent = line.removePrefix("event:").trim()
                        } else if (line.startsWith("data:")) {
                            val raw = line.removePrefix("data:").trim()
                            val parsed = mutableMapOf<String, String>()
                            runCatching {
                                val obj = VeecoJson.parseToJsonElement(raw).jsonObject
                                for ((k, v) in obj) {
                                    (v as? JsonPrimitive)?.contentOrNull?.let { parsed[k] = it }
                                }
                            }
                            trySend(TaskSSEEvent(currentEvent, parsed))
                            if (currentEvent == "done" || currentEvent == "error") break
                        }
                    }
                }
                close()
            } catch (e: Exception) {
                close(e)
            }
        }
        worker.isDaemon = true
        worker.start()

        awaitClose {
            call.cancel()
            worker.interrupt()
        }
    }
}
