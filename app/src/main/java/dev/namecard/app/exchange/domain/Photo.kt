package dev.namecard.app.exchange.domain

// 도메인 계층: 내 전자명함 사진을 올리기 전에 줄이는 규칙(가운데 정사각형으로 자르기, 긴 변 512px, 200KB 안팎 JPEG).
// 그림을 실제로 읽고 쓰는 일은 데이터 계층(PhotoImages.kt)이 이 규칙대로 한다. 서버도 한 번 더 같은 모양으로 정리한다.

/** 올리는 사진의 한 변(정사각형). */
const val PHOTO_EDGE = 512

/** 올리는 사진 크기 목표. 품질을 낮춰 가며 이 안에 들게 한다. */
const val PHOTO_TARGET_BYTES = 200 * 1024

/** JPEG 압축 품질을 이 순서로 낮춰 본다. 마지막 값으로도 넘으면 그대로 올린다(서버 한도 1MB 안이다). */
val PHOTO_QUALITIES = listOf(90, 82, 74, 66, 58, 50)

/** 원본 안에서 잘라 낼 가운데 정사각형. */
data class SquareCrop(val left: Int, val top: Int, val size: Int)

fun squareCrop(width: Int, height: Int): SquareCrop {
    val size = minOf(width, height)
    return SquareCrop((width - size) / 2, (height - size) / 2, size)
}

/**
 * 원본을 읽을 때 줄이는 배율(2의 거듭제곱). 짧은 변이 PHOTO_EDGE 아래로 내려가지 않는 가장 큰 값.
 * 큰 사진(예: 4000×3000)을 통째로 메모리에 올리지 않게 한다.
 */
fun sampleSizeFor(width: Int, height: Int, edge: Int = PHOTO_EDGE): Int {
    var sample = 1
    while (minOf(width, height) / (sample * 2) >= edge) sample *= 2
    return sample
}

/** 정사각형으로 자른 뒤의 한 변을 PHOTO_EDGE 이하로. 작은 사진은 키우지 않는다. */
fun finalEdge(cropSize: Int): Int = minOf(cropSize, PHOTO_EDGE)
