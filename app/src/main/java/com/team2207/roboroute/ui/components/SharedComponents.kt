package com.team2207.roboroute.ui.components

import android.content.Context
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.dp
import com.team2207.roboroute.R

fun getFieldImageResId(
    context: Context,
    game: String,
): Int? {
    if (game.isBlank() || game == "2026") {
        return R.drawable.field_2026
    }
    val resName = "field_${game.lowercase()}"
    val resId = context.resources.getIdentifier(resName, "drawable", context.packageName)
    return if (resId != 0) resId else null
}

@Composable
fun FullScreenImage(
    modifier: Modifier = Modifier,
    imageResId: Int? = R.drawable.field_2026,
) {
    if (imageResId != null && imageResId != 0) {
        Image(
            painter = painterResource(id = imageResId),
            contentDescription = "Full screen background image",
            modifier = modifier,
            contentScale = ContentScale.Fit,
        )
    } else {
        Box(
            modifier =
                modifier
                    .fillMaxSize()
                    .background(Color.White)
                    .border(2.dp, Color.LightGray),
        )
    }
}
