// Division of unsigned numbers by powers of two.
module divide (
    input logic [11:0] a,
    input logic signed [7:0] c,
    output logic [11:0] quotient, remainder, by_one, rest_of_one, sum, big,
    output logic [3:0] narrow,
    output logic [19:0] wide, wide_rest,
    output logic [7:0] mixed, mixed_rest
);
    assign quotient = a / 12'd64;
    assign remainder = a % 12'd16;
    assign by_one = a / 12'd1;
    assign rest_of_one = a % 12'd1;
    // The carry is lost here, but not below.
    assign sum = (a + 12'd4000) / 12'd16;
    assign big = a / 20'h80000;
    assign narrow = a / 12'd256;
    assign wide = (a + 12'd4000) / 12'd16;
    assign wide_rest = (a * 20'd3) % 20'd1024;
    // One operand without a sign makes both unsigned.
    assign mixed = c / 8'd4;
    assign mixed_rest = c % 8'd32;
endmodule
