# Keep Kotlinx Serialization models
-keepattributes *Annotation*, InnerClasses
-dontnote kotlinx.serialization.AnnotationsKt
-keepclassmembers class kotlinx.serialization.json.** {
    *** Companion;
}
-keepclasseswithmembers class kotlinx.serialization.json.** {
    kotlinx.serialization.KSerializer serializer(...);
}
-keep,includedescriptorclasses class com.veeco.mobile.model.**$$serializer { *; }
-keepclassmembers class com.veeco.mobile.model.** {
    *** Companion;
}
-keepclasseswithmembers class com.veeco.mobile.model.** {
    kotlinx.serialization.KSerializer serializer(...);
}
