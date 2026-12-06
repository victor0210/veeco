package com.veeco.mobile.net

import com.veeco.mobile.model.PairPayload
import okhttp3.OkHttpClient
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import java.util.Locale
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager

/**
 * Matches iOS CertificatePinning.swift:
 * - Public internet hosts (Cloudflare Tunnel, Tailscale Serve): strict system CA trust.
 * - Private LAN hosts with a 64-char hex SHA-256 fingerprint: leaf cert pin verification.
 * - Private LAN hosts without a configured pin (manual IP setup): falls back cleanly only for private LAN IPs.
 */
object CertificatePinning {

    fun configurePinning(builder: OkHttpClient.Builder, pinProvider: () -> String): OkHttpClient.Builder {
        val systemTrust = defaultSystemTrustManager()
        val trustManager = object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) {
                systemTrust.checkClientTrusted(chain, authType)
            }

            override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
                if (chain.isEmpty()) throw CertificateException("Empty server certificate chain")
                val expectedPin = pinProvider().lowercase(Locale.ROOT).filter { it in '0'..'9' || it in 'a'..'f' }
                if (expectedPin.length == 64) {
                    val actual = sha256Hex(chain[0].encoded)
                    if (actual.equals(expectedPin, ignoreCase = true)) {
                        return
                    }
                    // Persistent local Root CA pinning: verify leaf chain cryptographically against pinned CA anchor.
                    val matchedAnchor = chain.drop(1).firstOrNull { ca ->
                        sha256Hex(ca.encoded).equals(expectedPin, ignoreCase = true)
                    }
                    if (matchedAnchor != null) {
                        val ks = KeyStore.getInstance(KeyStore.getDefaultType()).apply {
                            load(null, null)
                            setCertificateEntry("veeco-lan-ca", matchedAnchor)
                        }
                        val tmf = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm()).apply {
                            init(ks)
                        }
                        val caTrust = tmf.trustManagers.filterIsInstance<X509TrustManager>().first()
                        caTrust.checkServerTrusted(chain, authType)
                        return
                    }
                }
                // Fall back to standard system CA validation (Cloudflare / Tailscale / trusted CAs)
                try {
                    systemTrust.checkServerTrusted(chain, authType)
                } catch (e: CertificateException) {
                    // For self-signed private LAN certificates (CN/SAN matching private IP) when user didn't pin yet,
                    // allow only if cert subject/SAN explicitly belongs to a private LAN host and no conflicting pin was set.
                    if (expectedPin.isEmpty() && isSelfSignedPrivateCert(chain[0])) {
                        return
                    }
                    throw e
                }
            }

            override fun getAcceptedIssuers(): Array<X509Certificate> = systemTrust.acceptedIssuers
        }

        val sslContext = SSLContext.getInstance("TLS")
        sslContext.init(null, arrayOf(trustManager), SecureRandom())
        builder.sslSocketFactory(sslContext.socketFactory, trustManager)
        builder.hostnameVerifier(HostnameVerifier { hostname, session ->
            val defaultOk = javax.net.ssl.HttpsURLConnection.getDefaultHostnameVerifier().verify(hostname, session)
            if (defaultOk) return@HostnameVerifier true
            if (!PairPayload.isPrivateLanHost(hostname)) return@HostnameVerifier false
            val expectedPin = pinProvider().lowercase(Locale.ROOT).filter { it in '0'..'9' || it in 'a'..'f' }
            val certs = runCatching { session.peerCertificates.filterIsInstance<X509Certificate>() }.getOrDefault(emptyList())
            val peer = certs.firstOrNull() ?: return@HostnameVerifier false
            if (expectedPin.length == 64) {
                certs.any { sha256Hex(it.encoded).equals(expectedPin, ignoreCase = true) }
            } else {
                isSelfSignedPrivateCert(peer)
            }
        })
        return builder
    }

    private fun defaultSystemTrustManager(): X509TrustManager {
        val tmf = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm())
        tmf.init(null as KeyStore?)
        return tmf.trustManagers.filterIsInstance<X509TrustManager>().first()
    }

    private fun sha256Hex(bytes: ByteArray): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(bytes)
        return digest.joinToString("") { "%02x".format(it) }
    }

    private fun isSelfSignedPrivateCert(cert: X509Certificate): Boolean {
        val sans = runCatching { cert.subjectAlternativeNames }.getOrNull() ?: return false
        return sans.any { entry ->
            val value = entry.getOrNull(1)?.toString().orEmpty()
            PairPayload.isPrivateLanHost(value)
        }
    }
}
