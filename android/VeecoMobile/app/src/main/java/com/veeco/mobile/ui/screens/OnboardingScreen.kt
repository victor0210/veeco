package com.veeco.mobile.ui.screens

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import com.veeco.mobile.data.ConnectionManager
import com.veeco.mobile.model.SemanticTone
import com.veeco.mobile.model.RelayEndpoint
import androidx.compose.ui.text.input.PasswordVisualTransformation
import com.veeco.mobile.ui.components.SecondaryCapsuleButton
import com.veeco.mobile.ui.components.StatusPill
import com.veeco.mobile.ui.components.VeecoBrandBadge
import com.veeco.mobile.ui.components.VeecoCard
import com.veeco.mobile.ui.theme.VeecoTheme
import kotlinx.coroutines.launch

@Composable
fun rememberQrScannerLauncher(onScanned: (String) -> Unit): () -> Unit {
    val launcher = rememberLauncherForActivityResult(ScanContract()) { result ->
        val raw = result.contents
        if (!raw.isNullOrBlank()) {
            onScanned(raw)
        }
    }
    return {
        val opts = ScanOptions().apply {
            setDesiredBarcodeFormats(ScanOptions.QR_CODE)
            setPrompt("扫描 Mac 端「连接手机端」配对二维码")
            setBeepEnabled(false)
            setOrientationLocked(true)
        }
        launcher.launch(opts)
    }
}

@Composable
fun OnboardingScreen(
    connection: ConnectionManager,
    onOpenManual: (prefillLan: String, prefillHost: String) -> Unit
) {
    val c = VeecoTheme.colors
    val connState by connection.state.collectAsState()
    val launchScan = rememberQrScannerLauncher { raw -> connection.applyPairInput(raw) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(c.canvas)
            .statusBarsPadding()
            .navigationBarsPadding()
            .verticalScroll(rememberScrollState())
            .padding(22.dp),
        verticalArrangement = Arrangement.spacedBy(22.dp)
    ) {
        Spacer(Modifier.height(10.dp))

        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            VeecoBrandBadge(size = 54.dp, cornerRadius = 15.dp, iconSize = 30.dp)
            Text("Veeco", color = c.ink, fontSize = 34.sp, fontWeight = FontWeight.Bold)
            Text("原生连接你的 Mac 个人工作台", color = c.ink, fontSize = 19.sp, fontWeight = FontWeight.SemiBold)
            Text(
                "所有业务数据与 Agent 执行都保留在你的 Mac 本机。一次扫码自动配置局域网直连（锁定 TLS 指纹）与外出远程通道，手机端专注待拍板审批、对话协作与交付验收。",
                color = c.secondaryInk,
                fontSize = 14.5.sp,
                lineHeight = 21.sp
            )
        }

        if (connState.statusMessage.isNotBlank()) {
            Surface(
                shape = RoundedCornerShape(12.dp),
                color = c.warn.copy(alpha = 0.12f),
                modifier = Modifier.fillMaxWidth()
            ) {
                Text(
                    connState.statusMessage,
                    color = c.warn,
                    fontSize = 13.sp,
                    modifier = Modifier.padding(12.dp)
                )
            }
        }

        Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Button(
                onClick = launchScan,
                modifier = Modifier.fillMaxWidth().height(52.dp),
                shape = RoundedCornerShape(16.dp),
                colors = ButtonDefaults.buttonColors(containerColor = c.ink, contentColor = c.onInk)
            ) {
                Icon(Icons.Rounded.QrCodeScanner, null, modifier = Modifier.size(20.dp))
                Spacer(Modifier.width(8.dp))
                Text("扫码绑定 Mac 工作台", fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
            }

            OutlinedButton(
                onClick = { onOpenManual("", "") },
                modifier = Modifier.fillMaxWidth().height(48.dp),
                shape = RoundedCornerShape(14.dp),
                border = BorderStroke(1.dp, c.separator),
                colors = ButtonDefaults.outlinedButtonColors(contentColor = c.ink)
            ) {
                Icon(Icons.Rounded.Link, null, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(8.dp))
                Text("手动输入地址与配对码", fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
            }
        }

        if (connState.discoveredHosts.isNotEmpty()) {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    "局域网已发现的 Veeco 终端",
                    color = c.secondaryInk,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.SemiBold
                )
                connState.discoveredHosts.forEach { host ->
                    VeecoCard {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp)
                        ) {
                            Icon(Icons.Rounded.LaptopMac, null, tint = c.secondaryInk, modifier = Modifier.size(24.dp))
                            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Text(host.name, color = c.ink, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
                                Text(
                                    host.httpsURL.ifBlank { "正在解析地址…" },
                                    color = c.secondaryInk,
                                    fontSize = 12.sp,
                                    fontFamily = FontFamily.Monospace
                                )
                            }
                            if (host.httpsURL.isNotBlank()) {
                                SecondaryCapsuleButton("选用") {
                                    onOpenManual(host.httpsURL, host.name)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PairAuthorizationScreen(
    connection: ConnectionManager,
    onOpenManual: () -> Unit
) {
    val c = VeecoTheme.colors
    val connState by connection.state.collectAsState()
    val scope = rememberCoroutineScope()
    var pairCode by remember { mutableStateOf("") }
    var isSubmitting by remember { mutableStateOf(false) }
    val launchScan = rememberQrScannerLauncher { raw -> connection.applyPairInput(raw) }

    Scaffold(
        containerColor = c.canvas,
        topBar = {
            TopAppBar(
                title = {},
                colors = TopAppBarDefaults.topAppBarColors(containerColor = c.canvas),
                actions = {
                    TextButton(onClick = { connection.unbindProfile() }) {
                        Text("解绑", color = c.danger, fontWeight = FontWeight.Medium)
                    }
                }
            )
        }
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 22.dp, vertical = 12.dp),
            verticalArrangement = Arrangement.spacedBy(18.dp)
        ) {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                StatusPill(
                    text = connState.activeChannel.displayLabel,
                    tone = if (connState.activeChannel.isOnline) SemanticTone.OK else SemanticTone.WARN,
                    showDot = true
                )
                Text(
                    "授权连接 ${connState.profile?.displayHostname ?: "Veeco Mac"}",
                    color = c.ink,
                    fontSize = 24.sp,
                    fontWeight = FontWeight.Bold
                )
                if (!connState.needsRelayAddress) {
                    Text(
                        "请输入 Mac 工作台「连接手机端」生成的 15 分钟有效配对码，或直接重新扫码完成认证。",
                        color = c.secondaryInk,
                        fontSize = 14.sp,
                        lineHeight = 20.sp
                    )
                }
            }

            if (connState.statusMessage.isNotBlank()) {
                Surface(
                    shape = RoundedCornerShape(12.dp),
                    color = c.warn.copy(alpha = 0.12f),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(connState.statusMessage, color = c.ink, fontSize = 13.sp, modifier = Modifier.padding(12.dp))
                }
            }

            if (connState.needsRelayAddress) {
                Button(
                    onClick = onOpenManual,
                    modifier = Modifier.fillMaxWidth().height(50.dp),
                    shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = c.ink, contentColor = c.onInk)
                ) {
                    Icon(Icons.Rounded.Link, null, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(8.dp))
                    Text("粘贴完整绑定链接", fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                }
            } else {
                OutlinedTextField(
                    value = pairCode,
                    onValueChange = { pairCode = it },
                    placeholder = { Text("输入一次性配对码") },
                    singleLine = true,
                    textStyle = LocalTextStyle.current.copy(fontFamily = FontFamily.Monospace),
                    shape = RoundedCornerShape(14.dp),
                    modifier = Modifier.fillMaxWidth()
                )

                Button(
                    onClick = {
                        scope.launch {
                            isSubmitting = true
                            val ok = connection.submitPairCode(pairCode)
                            isSubmitting = false
                            if (ok) pairCode = ""
                        }
                    },
                    enabled = !isSubmitting && !connState.isPairing && pairCode.isNotBlank(),
                    modifier = Modifier.fillMaxWidth().height(50.dp),
                    shape = RoundedCornerShape(14.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = c.ink, contentColor = c.onInk)
                ) {
                    if (isSubmitting) {
                        CircularProgressIndicator(modifier = Modifier.size(16.dp), strokeWidth = 2.dp, color = c.onInk)
                        Spacer(Modifier.width(8.dp))
                    }
                    Text("验证并进入工作台", fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                }
            }

            OutlinedButton(
                onClick = launchScan,
                modifier = Modifier.fillMaxWidth().height(46.dp),
                shape = RoundedCornerShape(14.dp),
                border = BorderStroke(1.dp, c.separator),
                colors = ButtonDefaults.outlinedButtonColors(contentColor = c.ink)
            ) {
                Icon(Icons.Rounded.QrCodeScanner, null, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(8.dp))
                Text("重新扫码配对", fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold)
            }

            TextButton(
                onClick = onOpenManual,
                modifier = Modifier.align(Alignment.CenterHorizontally)
            ) {
                Text("修改连接地址", color = c.secondaryInk, fontSize = 13.5.sp)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ManualConfigSheet(
    connection: ConnectionManager,
    initialLan: String = "",
    initialHost: String = "",
    onDismiss: () -> Unit
) {
    val c = VeecoTheme.colors
    val existing = connection.state.collectAsState().value.profile
    var pasteURI by remember { mutableStateOf("") }
    var validationError by remember { mutableStateOf<String?>(null) }
    var hostname by remember { mutableStateOf(initialHost.ifBlank { existing?.displayHostname.orEmpty() }) }
    var lanURL by remember { mutableStateOf(initialLan.ifBlank { existing?.lanURL.orEmpty() }) }
    var remoteURL by remember { mutableStateOf(existing?.tailscaleURL.orEmpty()) }
    var certFP by remember { mutableStateOf(existing?.certSHA256.orEmpty()) }
    var pairCode by remember { mutableStateOf("") }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        containerColor = c.surface
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 20.dp)
                .padding(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("手动配置终端连接", color = c.ink, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                TextButton(onClick = onDismiss) { Text("关闭", color = c.secondaryInk) }
            }

            validationError?.takeIf { it.isNotBlank() }?.let { err ->
                Surface(
                    shape = RoundedCornerShape(12.dp),
                    color = c.warn.copy(alpha = 0.14f),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(err, color = c.ink, fontSize = 13.sp, modifier = Modifier.padding(12.dp))
                }
            }

            OutlinedTextField(
                value = pasteURI,
                visualTransformation = PasswordVisualTransformation(),
                onValueChange = { pasteURI = it },
                label = { Text("一键粘贴配对链接（veeco:// 或 https://）") },
                singleLine = true,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth()
            )
            if (pasteURI.isNotBlank()) {
                Button(
                    onClick = {
                        if (connection.applyPairInput(pasteURI)) {
                            validationError = null
                            onDismiss()
                        } else {
                            validationError = connection.state.value.statusMessage
                        }
                    },
                    shape = RoundedCornerShape(12.dp),
                    colors = ButtonDefaults.buttonColors(containerColor = c.ink, contentColor = c.onInk),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text("解析并立即连接")
                }
            }

            HorizontalDivider(color = c.separator)

            OutlinedTextField(
                value = hostname,
                onValueChange = { hostname = it },
                label = { Text("Mac 名称（可选）") },
                singleLine = true,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(
                value = lanURL,
                onValueChange = { lanURL = it },
                label = { Text("局域网地址（例如 https://192.168.1.8:8766）") },
                singleLine = true,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth()
            )
            val region = RelayEndpoint.region(remoteURL)
            if (region != null) {
                Text("云中继 · $region")
                TextButton(onClick = { remoteURL = "" }) { Text("更换远程地址") }
            } else OutlinedTextField(
                value = remoteURL,
                onValueChange = { remoteURL = it },
                label = { Text("远程地址（云中继需含 /t/节点 ID）") },
                singleLine = true,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(
                value = certFP,
                onValueChange = { certFP = it },
                label = { Text("局域网证书 SHA-256 指纹（可选）") },
                singleLine = true,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(
                value = pairCode,
                onValueChange = { pairCode = it },
                label = { Text("15 分钟一次性配对码") },
                singleLine = true,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth()
            )

            Button(
                onClick = {
                    if (connection.saveManualConfig(hostname, lanURL, remoteURL, certFP, pairCode)) {
                        validationError = null
                        onDismiss()
                    } else {
                        validationError = connection.state.value.statusMessage
                    }
                },
                modifier = Modifier.fillMaxWidth().height(48.dp),
                shape = RoundedCornerShape(14.dp),
                colors = ButtonDefaults.buttonColors(containerColor = c.ink, contentColor = c.onInk)
            ) {
                Text("保存并连接", fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
            }
        }
    }
}
